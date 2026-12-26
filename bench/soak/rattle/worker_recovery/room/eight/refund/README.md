# Can one worker return unused memory after the last refund?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Eight-worker workload](../)

## Expected behavior before measurement

Use the [experimental collector](../../../allocation/bounded/) for both
arms. Record how many bodies each worker collects and the final vector
capacity. Record each reservation's return on the same worker. Only
the atomic refund that brings the budget back to capacity may trigger
cleanup. Require an actual 4 MiB body as well. A one-byte chunked
upload also reserves 4 MiB and must never trigger cleanup.

Compare the same native executable with and without a call to
`std::alloc::release_kept()` after that refund. No handler waits
for other handlers. The client sends no body before all eight grants.
Expect one cleanup per full wave when enabled, zero when disabled.
Expect lower retained RSS with cleanup. Check for extra CPU per reply
and delayed GETs. Keep the original 10% quiet growth, both peak limits,
two-second small GET check and every previous failure.

RFC 9110 §10.1.1 and local policy govern Continue. Require complete
bodies and successful successors under RFC 9112 §§6.3 and 9.3. Every
wave must restore the 32 MiB credit. Keep both fixed and chunked
uploads, reuse and turnover, 20 steady clients and the tiny control.

## What can a refund tell us?

The [diagnostic](refund.patch) reads the old value from the existing
atomic addition in [Reservation::drop](../../../../../../../src/rattle/src/lib.rs).
This tells us which refund restored credit, even if two workers finish
close together. A subsequent load can select both. Another request may
already hold credit by the time the selected worker runs cleanup.

[Lean](Refund.lean) checks the selection for any nonempty sequence of
equal positive refunds in atomic order, starting empty with no intervening
charges. Assume the total fits the native counter, one refund per grant
and a uniform decoded length. [TLC](model/) checks two workers over two
waves and keeps the counterexamples to changing these assumptions.
Neither proves allocator behavior, worker availability or HTTP progress
under continuous traffic.

The [runtime](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/src/alloc.rt#L10-L18)
trims the caller's heap and unused storage of ended threads and returns
[shared kept blocks](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc/kept.rt#L68-L90).
Other live workers have separate heaps. The count records completed calls,
not the bytes they returned. The caller remains busy during cleanup.

The [adapter](../../../../../../../src/rattle/checks/soak.rs) creates one
counter set per worker in this build. Use the patch only with this adapter.
The instrumentation assumes its explicit worker count and diagnostic
constructor. It tracks positive charges after successful collection and
records the final vector capacity. It omits failed collections, intermediate
copies and allocator overhead.

Each worker must hold one upload because collection blocks until the
client sees all eight grants. The client checks all successors before
another wave. Once per three waves, a GET of `/totals` replaces the
ordinary settle request in both arms. [Replay](counts.py) checks the
cumulative counts by worker. It can catch missing refunds and impossible
changes between samples. It cannot establish the order of refunds or rule
out offsetting errors within one period. A [test](test_counts.py) shows
that assigning a final refund and its cleanup to a different eligible
worker can pass.

## Reproduce

From a disposable checkout of [fb96d8db](https://github.com/davidfowl/wirelab/commit/fb96d8db)
apply [growth.patch](../../../allocation/bounded/growth.patch), then
[refund.patch](refund.patch). Follow the [native build](../../../../../../../src/rattle/README.md)
for `//:soak`. Set `binary` to that executable. From the unmodified
driver checkout run the following with the pinned tools and TLC_JAR.

```sh
p=bench.soak.rattle.worker_recovery.room
r=bench/soak/rattle/worker_recovery/room/eight/refund
python -B -m unittest "$p.eight.refund.test_counts" "$p.test_eight" "$p.test_replay"
python -B -m "$p.eight.refund.model.check"
python -B -m "$p.replay" "$r/records" --refund --sha256 "$(cat "$r/sha256")" --lean
python -B -m "$p.eight.refund.compare" "$r/records"
python tools/netns.py python -B -m "$p.measure" "$binary" /tmp/refunds --refund
python -B -m "$p.replay" /tmp/refunds --refund --sha256 "$(sha256sum "$binary" | cut -d' ' -f1)"
```

Capture uses a fresh directory and exits 1 for missed limits. Replay
checks consistency including those failures. Linux denied network
namespace creation here. The comparisons ran serially on ephemeral
loopback ports. Reviewer native_build verified both patches by reversal,
audited the Bazel graph and reran native library and adapter actions
with Rattle 3237c149, cached standard library and eight unchanged
dependencies. The [binary](sha256) matched its compiler verdict. A clean
bootstrap remains under #11. This experiment changes no server or CI job.

## What changed at eight workers?

The [first series](records/) checked 6,480 replies in 20 fresh processes.
Every wave returned the full 32 MiB. Every worker collected and refunded
nine uploads per start. Full vectors ended at 4 MiB under both framings.
One-byte chunked bodies ended with eight slots despite the same charge.
Both tiny controls in each arm passed without a cleanup call.

The full-body results below exclude the tiny controls. Each row covers
eight starts with 2,592 replies. The growth limit is 10% above the first
quiet reading. The peak plan is startup plus 36 MiB. Final RSS is the
range across the last quiet readings. CPU includes the full server process
lifetime. Driver CPU and runnable wait cover active windows alone. Each
GET p99 is the maximum of 60 timings. It includes client scheduling after
coroutine entry. The table takes the worst period.

| Series | Cleanup | Growth misses | Peak misses | Final KiB | Server µs/reply | Worst GET ms | Driver CPU ms | Runnable ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| First | Off | 5 | 1 | 27,040–41,872 | 6,257 | 95.71 | 5,764 | 419 |
| First | On | 0 | 0 | 1,508–3,500 | 6,528 | 42.07 | 5,810 | 367 |
| Repeat | Off | 5 | 0 | 26,024–34,716 | 4,485 | 36.64 | 4,755 | 369 |
| Repeat | On | 0 | 0 | 1,508–3,496 | 5,875 | 40.28 | 5,411 | 473 |

Reviewer independent_wave ran the [repeat](review/) from a separate
archive of [ab432313](https://github.com/davidfowl/wirelab/commit/ab432313)
on the same host after checking the same executable and verdict.
Use `review` in place of `records` in both replay commands above.
Both captures exited 1. Preserve both results.

Reviewer independent_wave also reassigned every last refund and cleanup
to the next worker in the first series. All 60 snapshots changed and
replay gave identical results. In contrast, increasing one collection,
slot count, last refund or cleanup count failed replay. Selecting the
**first** refund also passes the model's per-wave count. The separate
ownership check rejects it. The native totals lack the atomic return
value needed to distinguish these choices directly.

Across both series all 12,960 counted replies passed. Each period of
three full waves recorded three cleanup calls when enabled and none
otherwise. Neither arm exceeded startup plus 64 MiB. The two quiet RSS
sources agreed throughout. Sampling gaps reached 291.12 and 229.78 ms.
Shorter peaks can escape sampling.

**Cleanup lowered final RSS in all 16 full pairs.** Without cleanup
all eight chunked starts and two fixed starts exceeded 10% growth.
All fixed starts without cleanup ended near 34,300 KiB, even the six
that passed. The first quiet reading explains the difference. For
example, first series start 0 began at 34,300 KiB while start 16 began
at 21,984 KiB.

Server CPU per reply rose about 4% in the first series and 31% in
the repeat. It rose in four full pairs in the first series and all
eight in the repeat. The worst GET changed direction between series.
Even tiny controls without any calls varied in cost on this shared host.

Keep #257 open. The diagnostic combines a capped collector with a
synchronized client and eight workers. Both arms include counters.
Neither runs the ordinary shipping path. Compare against that path and
test staggered arrivals before considering a server change. With
overlapping grants, the balance may never reach capacity. With an
isolated large upload, each request could pay the cleanup cost.
Keep sustained traffic in overnight CI under #9.
