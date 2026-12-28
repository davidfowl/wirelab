# Which side has the last fraction of a millisecond?

Local #303 policy. Keep [the combined listener](armed_move.md),
the eight-owner split test and its strict one-second limit. A
verified closing reply still occupies a seat until the server
completes its drain and frees that seat. Distinguish the two
directions of EOF under RFC 9112 §9.6. Never infer release from
the end of the client's reconnect.

On both ordinary and marked builds, bracket the client's existing
read through EOF after each announced closing reply. Retain the
separate close and reconnect clocks. For each marked waiter, match
the predecessor by port, watch, seat and acceptance stamp. Require
the client's read to end before close starts, and the server's
observed EOF to follow close start and precede release. Close can
still be returning when the server reads EOF. Do not order the
client's EOF observation against the return from shutdown_write.

Report whether any missed waiter could have met the deadline
if the server did no work after observing the donor's EOF, holding
all earlier events fixed. Compare the clocks before and after
release and preserve every failure. These are fresh observations.
They cannot recover missing server timestamps for the earlier
999.596 ms closing reply. Use one, two and four watches, eight
workers and eight total slots on CPUs 0 and 1 in both orders.

## What actually finished first?

**The next client can verify its reply before the prior client
records close returning.** In the marked two-watch reverse run
the old client verified its closing reply at 990.408 ms and read
EOF at 990.441 ms. It started closing at 990.449 ms. Blood read
zero at 990.519 ms, published the vacancy by 990.528 ms and
assigned the seat at 990.651 ms. The waiter verified at 990.904 ms.
The old client recorded close returning at **991.085 ms**.
The two EOFs and the return from close describe different events.

[First](armed-tail.jsonl.gz) and [independent reverse](armed-tail-reverse.jsonl.gz)
orders verified all 3,948 replies. Three of 12 waiters met the
deadline. In all five marked misses even the first attempt at the
final suffix came too late. Release took 8–38 µs from the server's
observed EOF across the six marked runs. Eliminating all time from
that EOF to verified reply cannot rescue any of the five on
these schedules. Changes to earlier exchanges can still matter.

In the ordinary one-watch reverse case the waiter missed by
**0.528 ms**. Two clients received announced closes. One
verified at 998.811 ms, read EOF at 999.352 ms and recorded close
returning at 999.618 ms. Its replacement handshake finished by
1000.076 ms, before the other client even attempted its last
suffix at 1000.330 ms. The other verified at 1000.691 ms, after
the waiter. The ordinary build has no seat marks. Neither client
clock can identify the predecessor or the delay after release.
Three ordinary launches had two closing replies. The driver
reconnects after each announcement, so the [single arrival
control](one_arrival.md) is a different workload.

### Which intervals overlap?

Marked cases only, µs. Read covers the client's call through EOF.
Close to zero runs from the start of closing the client to the
server's zero read. The next three columns run from there through
release, assignment and verified waiter reply. The last column
subtracts the server's zero read from the time the caller observed
close returning. It overlaps the other columns. A positive value
means the server read zero during the observed close interval.

| Order | Watches | Read | Close to zero | To free | To assigned | To verified | Close return − zero |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 1 | 73 | 252 | 9 | 15 | 911 | −16 |
| First | 2 | 35 | 430 | 14 | 17 | 1036 | 653 |
| First | 4 | 394 | 998 | 38 | 28 | 1319 | 37 |
| Reverse | 4 | 292 | 703 | 11 | 14 | 2865 | 976 |
| Reverse | 2 | 28 | 71 | 8 | 123 | 253 | 566 |
| Reverse | 1 | 1301 | 1224 | 10 | 338 | 1076 | −452 |

### How did scheduling vary?

Each entry gives ordinary / marked. Both use the additional client
read clocks. Times are ms. Extra sleep and reply verification
cover 39 exchanges of the first final sender. Replies start when
each send returns and include both runtime and client work.
CPU covers the process during the wave. Peak is server RSS in KiB.

| Order | Watches | Wait | Extra sleep | Replies | Server CPU | Driver CPU | Peak |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 1 | 994.468 / 1007.219 | 7.9 / 20.8 | 15.5 / 21.1 | 27.8 / 46.9 | 75.2 / 115.7 | 2680 / 2772 |
| First | 2 | 1019.217 / 1006.037 | 8.8 / 14.9 | 20.1 / 13.8 | 54.4 / 48.8 | 103.2 / 89.5 | 2836 / 2824 |
| First | 4 | 994.765 / 1014.540 | 10.1 / 15.0 | 10.8 / 16.7 | 42.1 / 67.1 | 67.3 / 105.2 | 3112 / 3192 |
| Reverse | 4 | 1049.661 / 1084.718 | 53.1 / 45.6 | 14.5 / 57.6 | 78.4 / 87.4 | 116.2 / 140.9 | 3104 / 3192 |
| Reverse | 2 | 1093.589 / 990.904 | 62.0 / 6.3 | 52.1 / 12.9 | 119.8 / 29.0 | 206.2 / 50.2 | 2868 / 2892 |
| Reverse | 1 | 1000.528 / 1265.814 | 16.9 / 131.7 | 9.5 / 141.0 | 28.9 / 160.4 | 67.0 / 326.2 | 2656 / 2820 |

## Checks and limits

The [client wrapper](armed_tail_capture.py) delegates the original
status, length, header and exact body checks. It brackets the
existing read to end of stream and retains the separate close
interval. [Replay](armed_tail.py) matches every observed EOF to
a client that announced closure and reconnected after request 40.
The [diagnostic build](armed_tail_build.py) reuses the [seat
marks](turnover_seat.md) and the armed listener's matching release
clock. The output shutdown mark follows the call. Neither clock
measures a packet on the wire. Logging and instrumentation can
change the schedule. Treat the marked arms as diagnostics only.

Reviewer admission_model proved [the remaining time identity](ArmedTail.lean)
and the limit of a zero-cost handover using one monotonic clock.
The [TLC model](TurnoverSeat.tla) checks identity with two possible
donors. It abstracts the socket operations. The [Vigil model](../../../../spec/vigil/refill_turnover.vigil)
checks both directions in the [first](armed-tail.trace) and
[reverse](armed-tail-reverse.trace) client and server projections.
Timestamp offsets are floored only after subtraction. Native
nanosecond checks run before projection.

The first reversed-EOF control passed unexpectedly when both
directions were in the same atomic step. The counts were correct
by the end of the step. A yield after the bad observation exposes
the violation. A [regression](test_armed_tail.py) removes that
yield again and requires the checker to report the missed fault.
The same tests preserve the waiter that finished before close
returned and the two-close ordinary near miss.

## Repeat

Use the [same native setup](armed_move.md#repeat), timing lock
and fresh paths. Reviewer rattle_watches rebuilt the marked
example from eef3d436 plus the diagnostic, matched both binary
pins and ran reverse. Add `--reverse` to capture and replay in
that order. Both replays exit 1 to retain the deadline failures.

```bash
m=bench.blood.current_refill.global_watch
python -B -m "$m.armed_move" "$out/plain"
python -B -m "$m.armed_tail_build" "$out/marked"
taskset -c 0,1 python -B -m "$m.armed_tail_capture" "$out/tail.jsonl.gz" "$out/plain" "$out/marked"
model=spec/vigil/refill_turnover.vigil
"$VIGIL" check "$model"
"$VIGIL" mutants "$model"
python -B -m unittest "$m.test_armed_tail" "$m.test_turnover_seat" "$m.test_turnover_seat_model" "$m.test_vacant_trial"
python -B -m "$m.armed_tail" "$out/tail.jsonl.gz" --trace "$out/tail.trace" || test "$?" = 1
"$VIGIL" judge "$model" "$out/tail.trace" --unit ms
```
