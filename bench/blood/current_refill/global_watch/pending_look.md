# Can one outstanding worker hint replace several?

The [worker trace](look_turn.md) found the watch holder consumed 222
of 695 slow notifications on follow-ups 1–39. That count alone does
not tell us how many were outstanding at once. Check it directly.

Local #303 rule. Reserve one pending slow-visit Look per room
from before the free-worker decrement until consumption. A second
offer during this interval must leave the channel and free-worker
count unchanged. Restore the count and bit on failed enqueue.
Either receive path must clear the bit before the next take.
An unrelated watch transfer cannot clear it. Keep the independent
one-millisecond watchdog, the 50 µs threshold, all other messages,
the aggregate resource limits, response order (RFC 9112 §9.3.2),
client pauses, reuse checks and the strict one-second deadline.

Expect suppression if several slow visits hand off the watch before
a recipient takes the first hint. Keep delayed publication and
consumption as limits. Compare the plain candidate and a diagnostic
at one, two and four watches in both orders. Reject the extra atomic
if no meaningful reduction appears. No performance ranking.

## Decision

**Drop the extra atomic.** One of 952 earlier offers overlapped a
pending reservation. A worker can drain a message very quickly and
still leave the next sender free to enqueue. The 222 drains in the
previous experiment were a poor predictor of savings.

| Order | Watches | Offers | Same | Held already | None | Newer | Suppressed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 1 | 99 | 71 | 28 | 0 | 0 | 0 |
| Forward | 2 | 246 | 173 | 65 | 5 | 2 | 1 |
| Forward | 4 | 160 | 83 | 75 | 2 | 0 | 0 |
| Reverse | 4 | 201 | 119 | 72 | 10 | 0 | 0 |
| Reverse | 2 | 129 | 82 | 44 | 3 | 0 | 0 |
| Reverse | 1 | 117 | 81 | 33 | 3 | 0 | 0 |

In [forward](pending.jsonl.gz), room 1 turn 119 saw the bit set
on follow-up 30. The estimate was 70,638 ns. A holder drained
turn 118, but the logs cannot tell us which reservation overlapped
119. Two messages found a later publication. Reviewer rattle_watches
rebuilt both examples independently, matched [both hashes](look_capture.py)
and observed zero suppressions in [reverse](pending-reverse.jsonl.gz).
All successful messages matched, with no Full or Closed send.

All 3,948 replies checked out. Only the two plain two-watch waits
passed. On all ten misses the first final suffix was already late.
On four of six marked misses even subtracting dispatch through
response preparation from each path leaves every final attempt
late, holding everything else fixed. The [same timing definitions](look_turn.md)
apply below. Pairs are plain / marked. The last two columns show
the first final sender on the marked run. Times are ms, RSS in KiB.

| Order | Watches | Wait | Server CPU | Driver CPU | RSS | Extra sleep | Replies |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 1 | 1060.015 / 1004.488 | 120.076 / 62.761 | 160.670 / 77.945 | 2720 / 2808 | 10.761 | 18.782 |
| Forward | 2 | 993.470 / 1044.346 | 80.928 / 147.139 | 94.411 / 166.639 | 2848 / 2920 | 32.020 | 35.158 |
| Forward | 4 | 1008.127 / 1013.946 | 139.415 / 129.214 | 128.472 / 116.901 | 3132 / 3192 | 12.938 | 18.627 |
| Reverse | 4 | 1113.417 / 1174.948 | 236.257 / 361.988 | 188.550 / 356.835 | 3120 / 3204 | 75.701 | 136.810 |
| Reverse | 2 | 993.470 / 1016.139 | 73.916 / 91.874 | 97.436 / 93.124 | 2848 / 2892 | 12.850 | 15.806 |
| Reverse | 1 | 1307.181 / 1247.120 | 325.054 / 260.815 | 396.270 / 255.376 | 2728 / 2824 | 160.982 | 129.932 |

The [separate split check](pending-split.jsonl.gz) on the plain
build passed 2/6 with client tracing off and 2/6 with it on.
Keep the four-watch failure at **1000.101 ms**. The first attempt
was at 997.608 ms, the closing sender attempted at 997.665 ms
and verified at 999.192 ms. The other three traced misses were
late before the first attempt. Logging and scheduling vary enough
to preclude inferring the cost of the bit from these samples.

All [public and handover checks](pending-gates.txt) passed at
one, two and four watches. The store passed [12 full](pending-full.jsonl)
and [eight uneven](pending-skew.jsonl) cases. The longest waits
with 65 newcomers were 391.846, 283.774 and 324.982 ms respectively.
All 512 reuses, 84 ordered pairs, three EOF cases and 384
interleaved replies passed.

## What the checks cover

[The generator](pending_look.py) changes the guarded example and
store derived from e19c5f8a. A successful swap from false reserves
the slow path before the channel debit. Full and Closed undo the
debit before release. A holder in `take_job` refunds the count.
A waiting recipient in `without_watch` has already registered.
Both clear the reservation. A successful sender does no further
cleanup because a newer reservation may already exist.

Reviewer admission_model checked [signed arithmetic](PendingLook.lean)
and [276 TLC states](PendingLook.tla) with two senders, one room,
three waiters and a one-place channel. Nine mutations failed.
Reviewer blood_hot ran the [native fixture](test_pending_native.py)
on 40 Lean vectors with real atomics and a one-place Blood channel.
Six altered builds failed, including an unrelated Look clearing
the bit. The native fixture is sequential. The two additional
[Vigil scenarios](../../../../spec/vigil/refill_news.vigil) cover
overlap and refusal with three fault controls. No trace matching
is claimed for Vigil. These checks assume no signed overflow.
They exclude final disposal by `close_drain` when destroying the
room and establish neither fairness nor sufficient wakeups.

## Repeat

Use the [same environment and order](look_turn.md#repeat).
Append `--reverse` to capture and replay on the second build.
Use new files for each capture. Both archived orders and the
separate split replay exit 1 as required by the original gate.

```bash
m=bench.blood.current_refill.global_watch
python -B -m "$m.pending_look" "$out/plain"
python -B -m "$m.pending_look" "$out/marked" --marked
python -B -m "$m.pending_look" "$out/store" --store
taskset -c 0,1 python -B -m "$m.look_capture" "$out/hints.jsonl.gz" "$out/plain" "$out/marked" --pending
python -B -m "$m.look_turn" "$out/hints.jsonl.gz" --pending
taskset -c 0,1 python -B -m "$m.vacancy_gate" --pending-look --binary "$out/plain"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --pending-look --binary "$out/plain" --split "$out/split.jsonl.gz"
pin=924e4a61e3f24423baaf01dec845658cfe4aee34505b4acbd1a6085abd5eb1fc
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
python -B -m unittest "$m.test_look_turn" "$m.test_pending_look_model" "$m.test_pending_native"
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
```
