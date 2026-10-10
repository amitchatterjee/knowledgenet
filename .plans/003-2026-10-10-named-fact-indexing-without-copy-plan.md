# Named-fact matching without Wrapper's copy-on-insert

Status: **PROPOSED — not started**. Like `002-...-exploratory-plan.md`, this is a
measure-then-decide plan: each phase produces a number or a working prototype, not a merged
feature. Phase 0 exists to confirm the premise is worth the API-surface work in Phases 2+ before
committing to it.

## Context

Found while reviewing `src/knowledgenet/ftypes.py`, `factset.py`, and `util.py` against a concrete
consumer (`py-crs`'s `facts_loader.py`) for `002-...-exploratory-plan.md`'s performance question.

`util.of_type()` already resolves a plain object's match-type as `type(fact)`:

```python
def of_type(fact: object) -> type | str:
    return type(fact) if type(fact) != Wrapper else fact.of_type
```

So `Fact(of_type=Line, ...)` already matches a real `Line` instance directly, today, with zero
engine changes — nothing about "typed matching" needs inventing. The gap is narrower and more
specific: **`named=` matching only works for `Wrapper` instances**, because `of_type()` only
special-cases `Wrapper` to report a logical name instead of its real type. `py-crs` needs `named=`
for exactly one reason — `duplicate_line_check` (and similar inter-line rules) must address the TBA
line and a history line separately even though both are plain `Line` instances — so
`facts_loader.py` wraps *every* line via `Wrapper(named=..., input=line, **line.model_dump())`,
whether or not that particular line actually needs role disambiguation.

That wrapping has a real, measurable cost, orthogonal to anything about static vs. dynamic typing:

- **At insertion:** `line.model_dump()` (full Pydantic serialization) plus one `setattr` per field,
  for every line, every claim, every transaction.
- **At every read during matching:** `this.proc` reads off the *Wrapper's* copied `__dict__`, not
  off the original `Line` — an indirection layer that buys nothing, since the data already existed
  in a typed object before the copy.

**The fix is not "wrap more cheaply."** A thin `__getattr__`-delegating proxy instead of eager
copying would make insertion cheaper but reads *more* expensive (a failed lookup on the proxy, a
`__getattr__` call, then a second dict hop on the real object) — and reads vastly outnumber
insertions per fact across a rule session, so that trade is net negative. The fix is to stop
requiring *any* wrapper for facts that don't need role disambiguation, and to give facts that *do*
need it a name without copying their data to get it — i.e., move the name from being a property of
a copied fact object to being a property of *how the fact was inserted*.

## Design question

Where should the "name" live if not on a copied `Wrapper`? Candidates, to be settled in Phase 2:

1. **A new `Factset` index**, `_name_to_facts: dict[str, set[object]]`, populated at insertion time
   from an explicit `name` argument — independent of `_type_to_facts`. `Fact(named='tbaLine', ...)`
   matching consults this index instead of (or in addition to) `of_type()`.
2. **A minimal `Named` marker**, structurally like `Wrapper` but holding only `(name, fact)` — no
   `**kwargs`/`setattr` copying at all, no `model_dump()`. `of_type()` would need a second
   special-case branch for it, and matching code would need to unwrap it to get the real fact for
   `this` inside `matches=`/`then=` closures (today, `this` for a `Wrapper` fact *is* the Wrapper —
   this would change that for the new marker, which is itself a rule-author-visible behavior
   difference worth flagging explicitly rather than discovering by accident).
3. **An explicit `name=` parameter on `controls.insert()`/`controls.update()` and
   `Service.execute()`'s initial `facts` argument** — feeding option 1's index directly, with no new
   fact-level type at all. Likely the lowest-friction option for both insertion-time call sites, but
   touches three public signatures (`insert`, `update`, `execute`), all outside `core/` per
   `CLAUDE.md`'s compatibility note, so it has to be additive (optional, defaulted) rather than
   breaking.

All three need `Fact(named=...)` matching's actual lookup — wherever that resolves today (`node.py`
and/or `core/graph.py`, not yet traced in detail) — updated to consult the new index. That tracing
is Phase 2's first task, before picking between the three options above.

## Phases

### Phase 0 — Confirm the premise is worth it

Profile how much of a representative run is actually `Wrapper` construction and the
`facts_loader.py` wrapping loop specifically — not total runtime (that's `002`'s Phase 0), just this
one slice. Reuse `002`'s profiling methodology (`cProfile`/`py-spy`) and, if `002`'s Phase 0 has
already run by the time this starts, its same workload(s) — ideally including `py-crs` +
`py-crs-rules-exemplar/test/perf/`, per the discussion that led to this plan, not just
`knowledgenet-examples/autoins`. Break out: time in `Wrapper.__init__`, time in
`model.model_dump()` calls from `facts_loader.py`, and total `setattr` call count attributable to
fact wrapping. If this is a small fraction of total runtime, say so plainly and stop — Phases 1+
aren't worth the public-API surface area for a marginal win.

### Phase 1 — The free case: stop wrapping facts that don't need a name

Pick a `py-crs` fact that's currently wrapped but never matched via `named=` (if one exists — audit
`facts_loader.py` and the rule files under `py-crs-rules-exemplar/concept/` to confirm; `RuleConfig`
or `Patient`-style facts are plausible candidates, but confirm rather than assume). Change it to be
inserted as the plain typed object and matched via `of_type=`. No engine change needed — this
exercises the already-working path from the Context section. Confirm existing tests
(`knowledgenet`'s own `test/unit/`, plus whatever `py-crs` has) stay green, and get a measured delta
for this one fact type as a sanity check on Phase 0's profile before touching anything bigger.

### Phase 2 — Trace `named=` matching, then prototype the factset index

First, actually trace where `Fact(named=...)` resolves against the factset today (`node.py`,
`core/graph.py`) — Context's "Design question" section is deliberately unresolved on this until it's
traced, not guessed. Then prototype whichever of the three design options (or a combination) comes
out of that tracing as the least invasive, behind a feature-flag-free code path (i.e., make it the
only path, since this is a prototype branch, not a shipped dual-path). Get `duplicate_line_check`
specifically working against un-copied `tbaLine`/`histLine` facts end-to-end as the proof case,
since it's the actual motivating example from `py-crs`.

### Phase 3 — Backward compatibility check

Existing `Wrapper`-based rules (this project's own `test/unit/` suite, `knowledgenet-examples`, and
whatever of `py-crs` exists) must keep working completely unchanged — this is additive, not a
replacement of `Wrapper`. Run the full existing test suites against the Phase 2 prototype with no
test modifications. Any failure here is a design problem in Phase 2's chosen approach, not a test to
"fix."

### Phase 4 — End-to-end measurement against `py-crs`

Rerun `py-crs` + `py-crs-rules-exemplar/test/perf/` (same workload as `002`'s Phase 0/1, for
comparability) with `duplicate_line_check`'s facts un-copied per Phase 2, measure the wall-clock
delta against the current all-`Wrapper` baseline. This is the number that actually answers "was
this worth it" — Phase 0's profile is a prediction, this is the result.

### Phase 5 — Recommendation and sequencing relative to `002`

Write up: adopt / adopt-with-changes / not worth it, with Phase 4's number. If adopted, this is
independent of whatever `002` concludes about PyPy/mypyc/Nuitka/Codon — it changes nothing about
rule-author-facing syntax (the hard constraint from `002` is untouched; `this.proc` reads
identically before and after) and is additive to the public API, so there's no reason to sequence it
*after* `002`'s precompilation decision. If both pan out, they compound (less work per fact
insertion/read *and* a faster interpreter/JIT underneath it).

## Explicitly out of scope

- Removing or deprecating `Wrapper` — it stays for facts that benefit from ad hoc, undeclared
  attribute bags (config injection without a dedicated class is a real use case `Wrapper` serves
  well); this plan only stops requiring it for facts that already have a real type and don't need
  that flexibility.
- Any change to rule-author-facing syntax — `matches=`/`then=` closures, `assign()`, `ctx` stay
  exactly as they are. This is entirely an insertion/indexing-layer change.
- Collector/`EventFact` infrastructure facts — out of scope unless Phase 2's tracing finds they
  share code paths with `named=` matching in a way that can't be avoided.
- The precompilation options in `002` — orthogonal, not a dependency either direction.

## Open questions / risks

- `core/graph.py`/`node.py`'s actual `named=` resolution logic is unread as of this plan being
  written — Phase 2 could find the change is smaller or larger than the Design section's three
  options anticipate. That's expected; the tracing step exists precisely because this wasn't known
  up front.
- If a `Named` marker (option 2) is picked and it changes what `this` is inside a `matches=`/`then=`
  closure for named facts (the real fact vs. today's Wrapper-is-`this` behavior), that's a
  rule-author-visible behavior change for anyone already using `named=` — needs explicit callout in
  whatever release notes/docs this lands with, not just in this plan.
- `factset.py`, `controls.py`, and `service.py` are public API (outside `core/`, per `CLAUDE.md`) —
  any signature change must be additive/optional-parameter, not breaking, confirmed against
  `CLAUDE.md`'s compatibility note before Phase 2 settles on an approach.
