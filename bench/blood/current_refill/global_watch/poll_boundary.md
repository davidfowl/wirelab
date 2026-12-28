# How much happened after the poll returned?

Local #303 policy. Preserve the [fixed eight seats](current_main.md),
incomplete heads and ordered responses under RFC 9112 §9.3.2,
closing exchange under §9.6 and one second through verification.
Keep the [paired clocks](kernel_round.md) on the same requests.
Add times just before and after Blood's wait for readiness, plus
the event index in processing order. Carry them with the guest
through dispatch. Never attribute a pending report at worker
return to an earlier poll.

If scanning a batch of ready events explains the time from
transmission to dispatch, most of that interval must come after
the poll returns. Separate transmissions before entering the poll
from those that occurred during it. Count cases that the clock
uncertainty does not distinguish. Include each of 39 earlier
exchanges on each of eight connections and the original deadline
verdict. Use one, two and four watches and eight total workers,
once per width and in reverse on an independent build. Retain
the earlier unmodified and instrumented measurements.

## Keep the event order

In **1,847 of 1,872** earlier exchanges even the lower bound from
transmission to the return mark was longer than the remaining time
to dispatch. Removing everything after return up to dispatch on
every path puts **no** first attempt under one second. Reordering
the event list alone looks like a poor first target on these traces.

All 1,974 replies verified. All six waiters missed, and the earliest
final attempt was already late each time. Of the 1,872 earlier
transmissions, 1,726 occurred inside the wait bracket, 145 before
it opened and one was uncertain. Only 276 follow-ups were processed
after another event in that batch. The order includes listener and
wake events. A nonzero position need not mean another client ran.

[First](poll-boundary.jsonl.gz) and [independent reverse](poll-boundary-reverse.jsonl.gz)
orders on the same native pin. Times in ms. Before counts transmissions
strictly before the first mark. To return and after return sum time
from transmission to return and from return to dispatch respectively
on the earliest final sender's first 39 follow-ups. To return is
a lower bound with at most 0.040 ms uncertainty per sum. No scan
deletes all return-to-dispatch time. No overlap removes only time
inside both the transmission-to-return interval and the poll bracket.
Both recalculate the earliest final attempt across all eight paths.
Neither allows time to finish the request and serve the waiter.

| Order | Watches | Before | To return | After return | First attempt | No scan | No overlap | Verified |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 1 | 55 | 14.287 | 1.020 | 1160.420 | 1154.899 | 1144.340–1144.365 | 1167.323 |
| First | 2 | 17 | 6.064 | 0.090 | 1044.025 | 1043.935 | 1038.416–1038.452 | 1056.888 |
| First | 4 | 9 | 3.808 | 0.061 | 1003.341 | 1003.279 | 998.736–998.761 | 1004.683 |
| Reverse | 4 | 11 | 2.274 | 0.149 | 1005.124 | 1004.975 | 1000.851–1000.889 | 1006.096 |
| Reverse | 2 | 23 | 10.079 | 0.090 | 1028.821 | 1028.732 | 1022.413–1022.450 | 1030.499 |
| Reverse | 1 | 30 | 6.600 | 0.516 | 1045.546 | 1043.663 | 1032.351–1032.371 | 1047.257 |

Ranges rounded outwards. In reverse at four watches deleting all
transmission-to-return time gives 999.959 ms using the smaller
saving. That credits the wait for time before it started. Keeping
that time puts every attempt back above one second. Even removing
the entire observed overlap is optimistic. The interval can include
TCP delivery, scheduling, user-space work and time between polling
and recording the second clock. It does not identify syscall cost.
A change in any stage can change the rest of the schedule.

| Order | Watches | Server CPU ms | Driver CPU ms | Peak server KiB |
| --- | ---: | ---: | ---: | ---: |
| First | 1 | 119.106 | 268.700 | 2768 |
| First | 2 | 140.684 | 291.021 | 2920 |
| First | 4 | 43.754 | 99.869 | 3184 |
| Reverse | 4 | 52.691 | 111.529 | 3176 |
| Reverse | 2 | 62.462 | 127.938 | 2916 |
| Reverse | 1 | 68.168 | 167.449 | 2788 |

## Repeat

Use the [paired clock setup](kernel_round.md#how-to-check). The
[generator](poll_build.py) records the whole wait statement and
attaches the times and processing position only after a successful
call in welcome. The worker takes and clears them on entry.
[Replay](poll_boundary.py) requires a unique dispatch and output
pair and all 320 follow-ups to match a poll. A redispatch from a
pending report would lack a poll and fail this diagnostic. No such
case occurred. Neither these extra marks nor the packet probes are
present in the [ordinary split gate](current_main.md).

rattle_watches rebuilt the marked binary, verified the emitted
bracket and reproduced the reverse counts. admission_model checked
the interval arithmetic in [Lean](PollBoundary.lean). The original
Vigil deadline and bounded handover TLC checks still apply.
[Controls](test_poll_boundary.py) cover stale and missing clocks,
impossible positions and transmission straddling poll entry.
Both captures and replays report failure for deadline misses.

```bash
m=bench.blood.current_refill.global_watch
python -B -m "$m.poll_build" "$out/marked"
taskset -c 0,1 python -B -m "$m.poll_boundary" "$out/wave.jsonl.gz" --capture "$out/marked"
# Repeat with --reverse on the second build using a new file.
g=bench/blood/current_refill/global_watch
python -B -m "$m.poll_boundary" "$g/poll-boundary.jsonl.gz"
python -B -m "$m.poll_boundary" "$g/poll-boundary-reverse.jsonl.gz" --reverse
python -B -m unittest "$m.test_poll_boundary" "$m.test_kernel_round" "$m.test_armed_move_model"
```
