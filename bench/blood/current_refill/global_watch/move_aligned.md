# Can the watches wait between idle checks?

Local #303 policy. Keep [release protection](release_move.md),
the deadline, the two checks 50 ms apart, the final read, the
oldest eligible peer and the original connection budget. Apply
[the earlier aligned schedule](pace.py) to this build only.
Defer repeated scans while the oldest eligible idle connection
is protected or confirmation is pending. Busy slots must keep the
existing scan interval. No change to socket readiness processing.

Compare the two ordinary builds in both orders on CPUs 0 and 1,
eight workers and eight total slots. At one, two and four watches,
require both queued GETs in less than a second, an announced reply
to the 350 ms return on the same connection, retirement in the
silent case and all seven surviving sockets reusable. Expect
lower process CPU in the silent case. Keep each failure, measure
client scheduling and exchange separately and check the original
split and handover gates on the same binary.

## Isolate 200 ms without a send

If the process CPU comparison across the whole wave disagrees,
repeat the silent cases with a second pair of process clocks.
Start 50 ms after sending the tenth GET. Sleep for 200 ms, sample
both clocks again and ensure none of the eight owners is readable.
Keep both original deadlines, the client check for closure and
every survivor check. Expect the aligned schedule to spend less CPU
during this short pause when no one should retire. The process
clocks include every worker. This does not count polls by thread.

## What changed

The aligned build used less CPU in five of six quiet intervals.
**Keep it experimental.** The whole-wave CPU comparison reversed
on independent reproduction and the original split test passed
only 14/24. Lowering the cost of waiting on an idle connection
cannot by itself get an unfinished request to a response boundary.

[The build](release_move.py) applies `pace.align` after recording
a matching departure. The existing watch normally rechecks after
2 ms with a queued peer. When all slots are full and the oldest
eligible owner is protected, the new recheck is the earlier of
100 ms from now and 925 ms of idle age. A pending confirmation
can request its own due time. This sets `state.crowd`. The poller
still watches ready sockets and earlier deadlines. A wake does
not grant ownership. A change of oldest owner or epoch requires
a fresh decision.

## Which costs repeated?

In [forward](move-aligned.jsonl) and [reverse](move-aligned-reverse.jsonl)
all 24 ninth and all 24 tenth clients met one second. All 12
returning clients received verified closing replies. All 168
survivor checks passed on their original sockets. The reverse
reviewer rattle_watches rebuilt the aligned executable from
dc0ebfa8 plus the generator and matched its SHA-256. Each pair
uses ordinary releases with identical limits. Release denotes
the prior experimental fix alone.

Lower server CPU in all six forward pairs became higher CPU
in all six reverse pairs. At four watches with a silent owner,
63.536 → 11.471 ms became 51.309 → 186.930 ms. Client CPU also
rose sharply in reverse. This sample cannot attribute the
difference to order, host scheduling or either implementation.

Both orders combined, six observations per row. Times in ms.
CPU is median whole-wave process time, including setup, verification
and survivor checks. Wait is the maximum connect through verified
tenth reply. Lag is the maximum delay before starting the scheduled
return. Exchange is the maximum from that attempt through verified
reply. Peak is the maximum server RSS in KiB.

| Build | Return | Server CPU | Client CPU | Wait | Lag | Exchange | Peak |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Release | silent | 35.249 | 7.397 | 944.943 | — | — | 3044 |
| Aligned | silent | 30.450 | 21.280 | 984.640 | — | — | 3108 |
| Release | 350 | 12.207 | 11.458 | 315.045 | 0.138 | 2.207 | 3052 |
| Aligned | 350 | 20.500 | 19.213 | 376.676 | 5.684 | 49.844 | 3072 |

The [pause](move-pause.jsonl) and its [independent reverse](move-pause-reverse.jsonl)
use the same two pinned binaries. All 12 silent cases passed.
Each entry shows release / aligned process CPU in ms during the
pause alone. The two-watch forward aligned sample slept for
233.624 ms. The other 11 intervals lasted 200.153–200.955 ms.
Keep that unequal observation. No active throughput claim follows.

| Order | Watches | Server | Client |
| --- | ---: | ---: | ---: |
| Forward | 1 | 4.579 / 1.765 | 0.059 / 0.075 |
| Forward | 2 | 8.814 / 10.931 | 0.114 / 4.986 |
| Forward | 4 | 8.750 / 3.453 | 0.077 / 0.092 |
| Reverse | 4 | 9.827 / 4.865 | 0.064 / 0.763 |
| Reverse | 2 | 8.382 / 3.779 | 0.076 / 0.070 |
| Reverse | 1 | 5.528 / 1.246 | 0.063 / 0.106 |

## What keeps the gate open?

All six [public and handover checks](move-aligned-gates.txt)
passed. The original split workload passed [8/12](move-aligned-split.jsonl.gz)
and [6/12](move-aligned-split-reverse.jsonl.gz) in an isolated
reverse run. Six untraced misses lack a client timeline. For
the four traced misses the **earliest** attempt at a final suffix
among eight owners came 1000.698, 1008.404, 1022.764 and 1011.303 ms
after the waiter started. The recorded sleeps alone still left
some time. The earliest returning client's 39 previous exchanges
used 12.605–35.324 ms from send completion to client verification.
This includes scheduling and verification. It cannot isolate
server service time. The remaining interval from first suffix
attempt to verified waiter reply was 1.145–5.126 ms.

[Lean](ReleaseMove.lean) bounds the requested next scan in
nanoseconds assuming monotone time without overflow. [Native
checks](test_move_aligned_native.py) by blood_hot ran 12 scripted
schedules and injected one intervening vacancy. Eight controlled
mistakes failed, including a one-nanosecond oversleep and a stale
wake after election. [TLC](Recheck.tla) covers one change of oldest
in 25 ms steps. [Vigil](../../../../spec/vigil/refill_edge.vigil)
checks the protection and confirmation rules. Its [forward](move-aligned.trace)
and [reverse](move-aligned-reverse.trace) projections check the
return and second waiter only. Neither the models nor the ordinary
socket captures measure actual wake times inside the runtime.

## Repeat

Use the [release setup](release_move.md#repeat) with an empty
output directory, the same timing lock and CPU placement.
Repeat the three captures with fresh paths and `--reverse`.
Both saved split replays exit 1.

```bash
m=bench.blood.current_refill.global_watch
python -B -m "$m.release_move" "$out/release"
python -B -m "$m.release_move" "$out/aligned" --aligned
taskset -c 0,1 python -B -m "$m.move_aligned" "$out/cases.jsonl" --capture "$out/release" "$out/aligned" --trace "$out/cases.trace"
taskset -c 0,1 python -B -m "$m.move_aligned" "$out/pause.jsonl" --pause --capture "$out/release" "$out/aligned"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --move-aligned --binary "$out/aligned"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --move-aligned --binary "$out/aligned" --split "$out/split.jsonl.gz"
python -B -m unittest "$m.test_move_aligned" "$m.test_move_aligned_native" "$m.test_decision" "$m.test_move_replay" "$m.test_release_move_native" "$m.test_release_move_model"
```
