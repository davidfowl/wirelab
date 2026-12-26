# Does cleanup depend on which upload ends last?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Last refund](../)

## Expected behavior before measurement

The [local admission policy](../../../../../../../../src/rattle/src/lib.rs)
charges the full 4 MiB limit for a chunked request before Continue, even
when its eventual body is one byte. RFC 9110 §10.1.1 governs Expect.
Require a successful length and checksum for every upload followed by a
distinct successful GET on that socket (RFC 9112 §§6.3 and 9.3).

Grant a one-byte chunked upload and six full uploads. Leave the tiny
body pending. Finish the six, including their successors and 20
independent GETs, then grant one more full upload. With the final pair
outstanding, finish one and check its successor before sending the other
body. Swap only that order. Expect 4, 28, 24, 28 and 32 MiB free in
sequence. A spare worker must always be able to answer these probes.

Compare the ordinary native build with the same capped diagnostic
disabled and enabled. The [guard](../refund.patch) tests the length on
the refund restoring full credit. Expect one call per wave with the
full upload last, zero with the tiny upload last, even though both
orders transfer the same bytes. Expect lower retained memory only when
cleanup runs. Check the CPU and GET cost separately.

Keep three periods of three waves, checksums that change between waves,
eight workers, fixed and chunked full bodies, persistent connections
within each period and 324 counted replies per process. Keep the 10%
cold growth limit, startup plus 36 and 64 MiB peaks, two-second GET
limit and original server timeouts. At most seven grants overlap here.
This test does not replace the eight simultaneous upload checks.

## What changed when one byte came last?

The [first run](first/) and [independent reverse run](review/) each
missed the 10% quiet growth check on seven of twelve starts. Neither
exceeded either peak limit. All 7,776 counted replies passed and all
216 waves returned 32 MiB. The largest GET took 65.13 ms. The maximum
sampling gaps were 169.61 and 87.36 ms. We can miss short peaks.

Each row combines two starts with fixed and two with chunked full
bodies. The tiny body always used chunked framing. CPU covers the
whole server process including probes and shutdown, divided by 1,296
counted replies per row. The last two columns sum driver thread
execution and runnable wait from Linux schedstat during the active
windows. Accounting can cross observation boundaries. These numbers
cannot assign a slow GET to the server.

| Build | Last body | Growth misses | Final quiet KiB | Peak KiB | Server µs/reply | Worst period GET p99 ms | Driver ms | Queued ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Ordinary | Full | 3/4 | 24,796–31,620 | 31,620 | 3,942 | 28.97 | 2,017 | 168 |
| Ordinary | Tiny | 4/4 | 25,464–33,756 | 33,756 | 4,265 | 18.27 | 1,795 | 212 |
| Capped, keep | Full | 1/4 | 21,928–26,128 | 26,128 | 3,962 | 9.61 | 2,372 | 137 |
| Capped, keep | Tiny | 3/4 | 22,440–32,680 | 32,680 | 4,302 | 65.13 | 2,128 | 132 |
| Capped, trim | Full | 0/4 | 1,524–3,492 | 26,120 | 5,722 | 16.97 | 2,600 | 143 |
| Capped, trim | Tiny | 3/4 | 26,112–29,576 | 29,576 | 4,619 | 47.54 | 2,298 | 276 |

With a full body last, trim made nine calls per start. Final quiet RSS
fell in every pair against keep. CPU per reply rose in three pairs
and fell in the reverse chunked pair. With a tiny body last, trim made
zero calls. Even then CPU varied widely. The ordinary build also
differs in collection and instrumentation. Use keep to isolate the
cleanup decision.

The first fixed trim starts both passed. Full last moved from 1,488
to 1,524 KiB. Tiny last moved from 26,096 to 26,120 KiB. A high first
reading can hide retention. Preserve the growth limit and report
absolute quiet readings beside it.

Keep the server unchanged. Checking only the final body misses earlier
large bodies. Checking the reservation charge alone would also run
cleanup on the [all-tiny controls](../). Any replacement needs to
remember earlier work, avoid charging tiny-only traffic and demonstrate
progress when the budget stays partially occupied. #257 and overnight
qualification under #9 remain open.

## What the checks establish

[Mixed.lean](Mixed.lean) proves that body count and decoded bytes
determine the number of each size, and checks the implied capacity
sum. Assume only successful collections, no wrap and capacities of
eight and 4,194,304 bytes. Replay invokes the proved decoder on all
384 diagnostic worker intervals across both series. This accounts for
final vector capacity. Allocation traffic and returned pages are
outside the counters. The [model](model/) checks the two refund
orders and three counterexamples under its stated assumptions.

Reviewer native_build ran the reverse order from a separate archive of
[8f27d70b](https://github.com/davidfowl/wirelab/commit/8f27d70b)
on the same host and checked both pins and compiler verdicts. Two
[mutations](test_overlap.py) passed that revision. Moving a final
refund left a worker needing four initial batch slots in three waves.
Moving full bodies between workers required four extra grants in
three waves. Both now fail. Each tiny body occupies its worker through
the extra grant. In other waves a worker can take at most one initial
full upload and one extra. With a full body last the extra grants are
exactly the final refunds. With a tiny body last we can bound how many
extra grants each worker needed. Neither check recovers individual
worker assignments from period totals. A plausible one-nanosecond
change to an interior probe time still passes.

## Reproduce

Use the [ordinary build](../../../#reproduce) from f27b9441 and
[capped diagnostic](../#reproduce) from fb96d8db. Both base revisions
and driver base 15597d22 share the same src/rattle tree (773197b8).
These captures reused the native Rattle 3237c149 binaries. No fresh
bootstrap, shipping change or CI job. With the pinned tools on PATH
and TLC_JAR set, run from the root.

```sh
p=bench.soak.rattle.worker_recovery.room.eight.refund.overlap
f=bench/soak/rattle/worker_recovery/room/eight/refund/overlap
python -B -m unittest "$p.test_overlap"
python -B -m "$p.model.check"
python -B -m "$p.replay" "$f/first" --lean
python -B -m "$p.replay" "$f/review" --reverse --lean
python tools/netns.py python -B -m "$p.measure" "$ordinary" "$diagnostic" /tmp/forward
python tools/netns.py python -B -m "$p.measure" "$ordinary" "$diagnostic" /tmp/backward --reverse
```

Set ordinary and diagnostic to the corresponding executables and use
fresh output directories. Here namespace creation was denied. We used
exclusive ephemeral loopback ports in series. Both captures exited 1
for the retained growth misses. Replay checks consistency and accepts
the recorded failures. For new builds pass their SHA-256 digests to
replay with `--ordinary` and `--diagnostic`.
