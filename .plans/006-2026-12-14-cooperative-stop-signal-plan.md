# Cooperative stop signal for mid-execution termination (companion to `knowledgenet-rust`)

Status: **NOT STARTED** — companion to
`knowledgenet-rust/.plans/010-2026-12-14-cooperative-stop-signal-plan.md`, which **is** now
implemented on the Rust side (not yet committed), including a same-day design correction — see
"A layering lesson from the Rust side" below before reading further, it changes how to read the
rest of this file. Implementation not yet started on the Python side. This entry exists so the
Python engine doesn't silently drift out of parity if/when a downstream Python service layer needs
the same capability `rust-crs`'s planned gRPC service does. **Not being implemented in the
originating session** — read `knowledgenet-rust/.plans/010` in full (the finished version, not an
earlier draft) before starting here; it carries the real design discussion and reasoning this
entry only summarizes against the Python source.

## A layering lesson from the Rust side (read this first)

The Rust implementation's first pass put the `StopSignal`/`Arc<AtomicBool>` type directly into
`graph.rs` — the user caught this as a layering mistake: `Graph` is meant to stay a pure
graph-management module with no opinion on *why* a run might stop early (the same principle that
already keeps `Rule`/matching out of it). It was fixed by giving `Graph::run_with_matcher` a
generic, nameless `should_stop: Option<&dyn Fn() -> bool>` predicate instead of a concrete type,
and moving the concrete `StopSignal` type/reasoning into `session.rs`.

**This specific mistake cannot repeat on the Python side, for a structural reason worth stating
explicitly rather than assuming by coincidence**: `core/graph.py` never owned a "run loop" to
begin with. Unlike the Rust port's `Graph::run_with_matcher` (a divergence the Rust port itself
introduced — see `docs/DESIGN.md` §12/§13's "delegating the ordered-cursor/cache-invalidation
mechanics entirely to `Graph`"), the real Python architecture already has `Session.execute` owning
the `while element := self.graph.next_element():` loop directly (`core/session.py:66`) and calling
`node.execute()` itself; `Graph` only ever exposes cursor-stepping primitives
(`next_element`/`new_cursor`/`delete_element`), never a method that drives the whole run.
So the checkpoint described below was already placed in `core/session.py`, not `core/graph.py`,
from this plan's first draft — not because anyone avoided the Rust mistake here on purpose, but
because Python's own pre-existing `Graph`/`Session` split never gave stop-signal logic anywhere
else to go. Keep it that way: if `core/graph.py` ever gains new API surface while implementing
this, and that surface starts needing its own opinion on "why stop," that is the signal something
has drifted from Python's own existing architecture, not a sign to "catch up" with the Rust port's
first (wrong) draft.

## Motivation (same as the Rust side)

A downstream service wrapping `Service.execute`/`_execute_service` in a request/response boundary
(REST, gRPC, anything) needs to (1) enforce a per-request time budget that actually frees
resources when exceeded, not just stop a caller from waiting, and (2) honor genuine external
cancellation (client disconnect, explicit stop). Neither is reducible to "wrap the call in a
timeout at the transport layer" — a transport-level timeout only stops the *caller* from waiting;
it doesn't interrupt an in-progress, synchronous Python call running on whatever thread/process is
actually executing it (same problem the Rust side has with `spawn_blocking`, arguably worse given
the GIL/process-based deployment models a Python service would more typically use instead of true
OS-thread cancellation).

## Where the two checkpoints land, confirmed from the real source

1. **`core/session.py::Session.execute`** (`core/session.py:44`) — the
   `while element := self.graph.next_element():` loop (line 66) calls
   `node.execute(self.output_facts)` once per iteration (line 70), then processes that node's
   `changes` (`delete`/`insert`/`update`/`break`/`switch` — lines 78 onward). The new check
   belongs **after** that existing change-processing block (after whatever today's `break`/
   `switch` handling resolves to) and **before** advancing to `self.graph.next_element()`'s next
   pick — the same "finish the current node fully, then check" placement the Rust design uses,
   for the same reason: an explicit `then`-authored `break`/`switch` should still take precedence
   over an external stop landing on the same node.
2. **`service.py::Service._execute_service`** (`service.py:84`) — the
   `for ruleset in self.repository.rulesets:` loop (line 88) needs its own check at the top of
   each iteration, not only via whatever `session.execute()` (line 94) returns — same reasoning as
   the Rust design's point 2: a signal arriving in the gap between two rulesets needs to be caught
   before the next `Session` is even constructed, or the "skip every ruleset after the current
   one" requirement isn't actually met.

## Design shape (mirrors the Rust side's `StopSignal` as it now stands in `session.rs`, translated
to Python's concurrency primitives)

Python's exact equivalent of `Arc<AtomicBool>` depends on the deployment model that ends up
mattering here (thread-based: `threading.Event`; process-based workers: would need a different
cross-process primitive entirely — this is a bigger open question on the Python side than the
Rust side ever had, since `rust-crs`'s concurrency model was already decided to be
thread-pool-per-request or async-tasks-on-one-process). **Do not assume `threading.Event` is
correct without first confirming which concurrency model any actual Python service layer ends up
using** — this is explicitly flagged as undecided, not a porting detail to fill in mechanically.

- `Service`/`Session` gain an optional `stop_signal` parameter (mirroring how `node_sorter`/
  `global_ctx` are already threaded through `Service.__init__`/`_execute_service`/
  `Session.__init__` today), checked at the two points above.
- A new sentinel result distinct from the existing `switch`/`break` control-fact machinery —
  `_execute_service`'s own `switch_to`-detection pattern at lines 96-100 is the closest existing
  precedent to extend, not necessarily the right final shape.

## Non-goals / explicitly deferred here

- No implementation in this session or by this agent — the originating `rust-crs` session
  explicitly scoped this file to planning only.
- No decision on `threading.Event` vs. any other primitive until a real Python-side consumer (a
  REST/gRPC service layer) actually exists and its concurrency model is chosen — mirrors
  `knowledgenet-rust/.plans/010`'s own open question on the built-in deadline convenience, left
  unresolved rather than guessed at.

## Hand-off

Whoever picks this up next should re-verify the two line anchors above against the current
`core/session.py`/`service.py` (this entry was written against the versions read on 2026-12-14 —
they may have moved by the time this is picked up), and read
`knowledgenet-rust/.plans/010`'s full design discussion rather than just this summary.
