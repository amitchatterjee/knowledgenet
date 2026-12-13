# Reduce `node_sorter`/comparator insertion cost in `core/graph.py`

Status: **DONE (2026-12-12)** — both phases implemented and verified. Phase 2's API shape (below)
was discussed and agreed with the user before building.

## Context

Reported from a separate application (not `autoins`) with fact-heavy transactions that supplies a
custom `node_sorter` to `Service`/`Session`: profiling there shows the `node_sorter` comparator
taking more time, in aggregate, than the rules themselves, with the cost concentrated in initial
fact loading/graph construction. Two contributing factors were named: the comparator's own logic
has some cost, but the dominant one is call *count* — "the node sorter is called many many times."

Reading `core/graph.py` confirms why. `Graph.add()` (`graph.py:51-66`) dispatches on whether a
`comparator` is set:

- `comparator is None` (the default): `_add_by_ordinal` (`graph.py:96-113`) uses the
  `_ordinal_tail`/`_sorted_ordinals` auxiliary index + `bisect` to splice in O(1) after an O(log n)
  lookup — **zero** comparator calls, since there is none.
- `comparator` set (i.e. `node_sorter` given to `Service`/`Session`): `_add_scan`
  (`graph.py:68-94`) does a plain O(graph size) linear walk from `self.first`, calling
  `comparator(obj, element.obj)` once per existing element until it finds where the new one goes.
  Its own comment (`graph.py:69-73`) says this was a deliberate choice: "No evidence this path is
  ever hot in practice." There is now evidence.

Inserting n nodes this way costs O(n²) comparator calls, not O(n) or O(n log n) — exactly the
"called many many times" symptom. This is pure `Graph`-internal behavior; `core/session.py:303`
(`self.graph.add(node, node.rule.order)`) always passes `node.rule.order` as the ordinal
regardless of whether a comparator is active — it's just ignored by `_add_scan` today.

Two alternatives were discussed with the user, who confirmed both are worth pursuing, as two
separate implementation phases, with an explicit discussion gate before the second:

1. Make the comparator path itself O(log n) per insert instead of O(n) — purely internal to
   `Graph`, no change to `node_sorter`'s public signature or semantics.
2. For callers whose ordering is actually key-decomposable (the docs' own
   `custom_sorter` example, `node_a.rule.order - node_b.rule.order`, is exactly this shape), skip
   comparison-based insertion entirely by routing through the existing ordinal-style index with a
   per-node key computed once. This needs a small public API addition, which is why it's gated on
   a design discussion before any code is written.

## Phase 1 — Binary-search insertion for the comparator path (internal, no API change)

**DONE (2026-12-12).** Implemented as designed below. `uv run mypy src/knowledgenet` clean;
`uv run pytest -q` green, 134 passed (15 pre-existing `test_graph.py` comparator/ordinal tests
unchanged + 5 new ones: tie-breaking parity, two delete/reinsert parity cases including the
delete-from-the-middle-of-a-tied-run case, and a call-count assertion bounding total comparator
calls well below O(n²) for 500 adversarial-order inserts). Not yet done: the synthetic
benchmark comparing wall time/call count before vs. after at scale, and rerunning `autoins`'s
checksum suite - `autoins` doesn't exercise this path (no custom `node_sorter`), so that only
confirms zero regression on the unrelated default path.

### Design

Generalize the pattern `_add_by_ordinal` already uses for the default path — an auxiliary sorted
structure that supports O(log n) lookup, with the actual list staying a doubly-linked `Element`
chain spliced in O(1) once the neighbor is known — to the comparator path:

- Maintain a new auxiliary list, e.g. `self._sorted_by_comparator: list[Element]`, kept sorted by
  `comparator`, used only when `self.comparator is not None` (mirrors how `_ordinal_tail`/
  `_sorted_ordinals` are used only when `self.comparator is None`, per the existing comment at
  `graph.py:34-36`).
- On `_add_scan`, locate the insertion point via `bisect.bisect_right` over
  `self._sorted_by_comparator`, using `key=functools.cmp_to_key(self.comparator)` wrapping `obj` —
  O(log n) comparator calls instead of O(n). Use `bisect_right` (not `_left`) to preserve the
  current tie-breaking contract: `test_comparator_based_insert`'s sibling,
  `test_same_ordinal_ties_preserve_insertion_order`-style semantics — a new element compares equal
  to existing ones goes *after* them, preserving insertion order among ties, matching what the
  current linear scan does (it only inserts-before on a strict `< 0`).
- Splice the new `Element` into the linked list in O(1) using the neighbor found by the bisect
  index (same `_insert`/direct-append shape `_add_scan` already has), then insert into
  `self._sorted_by_comparator` at the same index (an O(n) array insert — a cheap pointer memmove,
  not a Python-level comparator call, which is the cost actually being eliminated).
- `delete_element` (`graph.py:147-188`) must also remove the deleted element from
  `self._sorted_by_comparator` when a comparator is active, mirroring the ordinal path's existing
  `_ordinal_tail`/`_sorted_ordinals` cleanup at `graph.py:170-181`. Locate it via the same
  `bisect_right`-with-`cmp_to_key` lookup, then scan the (typically short) equal-key run for the
  exact `Element` identity, since `bisect` alone only finds *a* position among equal keys, not
  necessarily this one.
- No changes to `Graph.__init__`'s public parameters, `Service`/`Session`'s `node_sorter`
  parameter, or any call site — this is entirely inside `core/graph.py`.

### Verification

- `uv run mypy src/knowledgenet` clean.
- Existing `test/unit/test_graph.py` comparator tests
  (`test_comparator_based_insert`, `test_comparator_disregard_ordinal`) must keep passing
  unchanged — they pin the exact ordering contract this phase must preserve.
- New tests in `test/unit/test_graph.py`:
  - Tie-breaking parity: equal-comparator-value inserts preserve insertion order (comparator
    analogue of `test_same_ordinal_ties_preserve_insertion_order`).
  - Delete/reinsert parity: delete an element under an active comparator, then reinsert, and
    confirm `self._sorted_by_comparator` stays consistent with the linked list (comparator
    analogue of `test_delete_tail_of_ordinal_bucket_then_reinsert`/
    `test_delete_only_element_of_ordinal_then_insert_neighbor`).
  - Call-count assertion: wrap the comparator in a counting shim, insert n elements in an
    adversarial order (e.g. strictly increasing, the current worst case), and assert the total
    call count is O(n log n) (e.g. bounded by `n * ceil(log2(n)) * small_constant`), not O(n²).
- `uv run pytest -q` — full suite green.
- Rebuild/run `autoins`'s suite (`uv sync --reinstall-package knowledgenet && uv run pytest -rPX -q`
  from `knowledgenet-examples/autoins`) — must stay green; `autoins` doesn't use a custom
  `node_sorter`, so this only confirms zero regression on the default (ordinal) path.
- New benchmark (scratchpad or `test/perf/`, since neither `knowledgenet` nor `autoins` ships a
  custom-`node_sorter` fixture today): a synthetic ruleset/comparator exercising `Graph` directly
  (or via `Service` with a `node_sorter` set) at a few scales (e.g. 300/500/1000 nodes), comparing
  comparator call count and wall time before/after. This is the actual evidence the fix worked,
  since neither `autoins`'s checksum suite nor `profile_engine.py` currently exercises the
  comparator path at all.

## Phase 2 — `node_key`-based ordinal-style fast path (API change)

**DONE (2026-12-12).** Built as agreed below, with the open questions resolved as follows:
mutually-exclusive with `node_sorter` (`ValueError` if both are set - checked in `Graph.__init__`,
the single choke point every construction path goes through, rather than duplicating the check in
`Session`/`Service` too); `node_key` fully replaces default ordering rather than composing with
`rule.order` (symmetric with how `node_sorter` already behaves); keys must support direct `<`
(typed `Any` internally in `core/graph.py` - `Hashable` alone doesn't guarantee `<` to mypy);
`docs/rule-service.md`'s "Custom Node Sorting" section updated with a `node_key` example and
guidance on when to prefer it. `uv run mypy src/knowledgenet` clean; `uv run pytest -q` green, 143
passed (7 new `test_graph.py` cases mirroring Phase 1's comparator coverage, plus a call-count
test proving `key_func` is called exactly once per insert - not O(log n) like the comparator path,
let alone O(n²) - and 2 new `test_node_sorter.py` end-to-end cases via `Service`, one of them the
mutual-exclusion check). Not yet done: the Phase 1 vs. Phase 2 wall-time/call-count benchmark
comparison and `docs/rule-service.md`'s cross-check against the reporting application's actual
`node_sorter` (to confirm it's really key-decomposable in practice, not just in the docs' example).

### Design sketch (as built)

For callers whose ordering reduces to a key computed independently per node (no need to compare
pairs at all), bypass comparison-based insertion entirely: compute `key(node)` once, and use the
same `_ordinal_tail`/`_sorted_ordinals`-style index the default path already uses — O(log n)
lookup via `bisect`, zero comparator calls, same as today's no-comparator case. This is strictly
cheaper than Phase 1 (O(log n) *key computations*, not O(log n) *pairwise comparisons*), but only
applies when the ordering is actually key-decomposable — not every valid `node_sorter` is.

Open questions to resolve with the user before writing any code:

- **Parameter shape.** A new `node_key: Callable[[Node], Hashable] | None` parameter threaded
  through `Service`/`Session`/`Graph` alongside the existing `node_sorter`/`comparator`, or some
  other shape (e.g. a single parameter that accepts either a 2-arg comparator or a 1-arg key
  function, detected by signature)? A separate parameter is more explicit; a unified one avoids
  growing the constructor surface further.
- **Precedence when both are given.** Mutually exclusive (error if both set), or does one take
  priority? Leaning toward mutually exclusive, since mixing them has no clear semantics.
- **Composability with the default ordinal.** Should `node_key` be allowed to compose with
  `rule.order` as a secondary tiebreaker (e.g. internally sorting by `(rule.order, node_key(node))`),
  or does supplying `node_key` fully replace ordinal-based ordering the same way `node_sorter` does
  today? The docs' own example (`node_a.rule.order - node_b.rule.order`) suggests real-world sorters
  may *only* care about `rule.order` plus something extra — worth confirming against the actual
  `node_sorter` in use in the reporting application before deciding.
- **Key comparability contract.** Require a key type that supports direct `<` comparison (int,
  `Decimal`, tuple of those) — matching the existing ordinal index's assumptions — rather than
  accepting another comparator at the key level (that would just reintroduce Phase 1's problem one
  layer down).
- **Backward compatibility.** Phase 1 already makes the existing `node_sorter` path fast enough
  that `node_key` is purely an opt-in upgrade, not a required migration — existing deployments
  using `node_sorter` keep working unchanged, at Phase 1's improved cost, if they never adopt
  `node_key`.
- **Documentation.** `docs/rule-service.md`'s "Custom Node Sorting" section (`rule-service.md:424-433`)
  would need a new `node_key` example and guidance on when to prefer it over `node_sorter`.

### Verification (once the design above is settled)

- `uv run mypy src/knowledgenet` clean.
- New `test/unit/test_graph.py`/`test_session.py` coverage for the `node_key` path, parity-checked
  against an equivalent `node_sorter` comparator on the same input.
- `uv run pytest -q` and `autoins`'s suite green (unaffected — `autoins` uses neither parameter).
- Benchmark comparing `node_key` against Phase 1's comparator path on the same synthetic
  workload used in Phase 1's verification, to quantify the additional win.
- `docs/rule-service.md` updated.

**Do not start this phase's implementation until the open questions above are discussed and
resolved with the user.**

## Phase 3 — considered and declined: caller-supplied ordinals for the initial batch

**NOT PURSUED (2026-12-12).** Discussed, not built.

Idea: for the specific real-world shape where each rule has one "primary" fact (the first
`when`), let the caller pass a list/dict of ordinals for the initial fact batch alongside
`Session.execute`'s usual params. Pre-sort that batch by the caller-supplied ordinal (zero
comparator calls — a plain key sort, not `cmp_to_key`) and bulk-build the linked list +
`_sorted_by_comparator` index for it in one O(n) pass, instead of n incremental
`_bisect_right_by_comparator` inserts. `node_sorter` would continue to govern every insertion
after the initial batch, unchanged.

This is not simply "use `node_key` instead of `node_sorter`" — `Graph`'s three insertion modes
are mutually exclusive, each with its own private auxiliary index (`_sorted_ordinals`/
`_sorted_by_comparator`/`_sorted_keys`), fixed for the session's lifetime. Switching modes
mid-session would leave the comparator path's `_sorted_by_comparator` empty for the initial
batch, silently corrupting later binary searches. The viable shape would instead be a bulk
pre-sort *within* comparator mode: sort the first batch by ordinal, build the comparator index
from the sorted result directly (no comparator calls, no incremental array-shift), then fall
through to the existing per-insert comparator path for everything afterward.

Declined because the expected win is second-order on top of Phase 1 (which already cut the
initial batch from O(n²) to O(n log n) comparator calls — the dominant pathology) while the risk
is disproportionate: new API surface through `Service`/`Session`/`Graph`, plus a correctness
contract — the supplied ordinals must induce exactly the order `node_sorter` would produce over
the same nodes — that fails *silently* if violated (nodes insert in a subtly wrong order, no
exception). Agreed to measure Phase 1's actual cost at the reporting application's real scale
first; only reconsider this if that measurement shows comparator calls (not array-shift or other
overhead) are still the bottleneck, and only with a plan for making the ordering contract fail
loudly rather than silently.
