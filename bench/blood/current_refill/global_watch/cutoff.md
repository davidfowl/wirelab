# When is a split wait already lost?

Local rule for #303. All eight seats are occupied. No handover
while an incumbent has a partial next request. Preserve every
reply in order and announce a close only on the last one
(RFC 9112 §§9.3.2 and 9.6). Keep the strict one-second gate.

In the [client loop](../../../../tests/library/idle_slots.py),
follow-ups 1 through 39 finish a GET and start the next one.
After each, the client waits for a verified reply and sleeps for
at least 30 ms. Follow-up 40 completes the last GET. Its trailing
sleep is irrelevant to the first possible handover.

Before looking at the results, ask how early the last path to a
timely handover disappears. For each round i through 39, at least
one client must have started sleep i strictly before the waiter's
deadline minus (40 - i) times 30 ms. For round 40 use the final
send attempt. Find the first round where **all eight** miss this
necessary condition. From that cutoff on, even zero cost for all
remaining exchanges and the handover cannot rescue this wait.
Earlier exchanges, including server work, can change the schedule.

Replay the [reply storage](reply_spare.md) orders and all prior
public split orders separately. Keep untraced failures separate.
Test equality, one nanosecond of slack, switching leaders and a
miss despite a timely attempt. Hold the caller, seat count and
client protocol fixed. Never substitute a predicted time for the
observed gate.

## Where a change could help

All six traced [forward](reply-split.jsonl.gz) and
[reverse](reply-split-reverse.jsonl.gz) misses had lost their last
chance **before the final send**. For three, even a perfect server
starting 280 ms into the wait would be too late. Focus on earlier
exchanges. Keep the seventh, untraced miss unclassified.
The original result remains 17 passes in 24 launches.

Times are ms from waiter start. Client counts describe the cutoff
round just before the threshold. No client had verified its reply
for that round. A send can reach the server before sendall returns.

| Order | Watches | Wait | Round | Cutoff | No attempt | Inside send | Send returned |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 2 | 1018.629 | 11 | 130 | 6 | 0 | 2 |
| Forward | 1 | 1002.402 | 39 | 970 | 6 | 0 | 2 |
| Reverse | 4 | 1121.652 | 11 | 130 | 2 | 0 | 6 |
| Reverse | 2 | 1095.678 | 29 | 670 | 6 | 0 | 2 |
| Reverse | 2 | 1054.949 | 16 | 280 | 1 | 0 | 7 |
| Reverse | 4 | 1106.593 | 35 | 850 | 5 | 2 | 1 |

For example, round 11 still requires 29 sleeps, or 870 ms.
The earliest sleep 11 began at 130.130 ms forward and 135.629 ms
in the four-watch reverse. Both are too late. The first client
at the cutoff differed from the first final sender in four of six
misses, according to admission_model's independent reconstruction
from 79fda111. That reviewer counted accumulated time above the
mandatory pauses separately per client and got the same six rounds.

Across 27 earlier orders on 14 builds, 180 of 324 waits passed.
77 misses lacked traces. Of the 67 traced misses, 55 crossed
before the last send, three first crossed at the last send, and
nine missed despite a timely attempt. Five thresholds precede the
actual waiter start. These are retrospective, conditional on when
the waiter actually started. Changing that start changes the result.
The earlier builds and schedules differ. These counts do not
estimate a failure rate.

## Where was the reply?

The six traces above have no packet timestamps. A separate
[stamped four-watch run](receipt_budget.md#independent-reverse-order)
missed at 1092.388 ms and first crossed at round 30, or 700 ms.
Three clients had yet to attempt that round. For all five that
had attempted it, including one still inside sendall, Linux had
already stamped the reply at least 1.852 ms before the cutoff.
Their first verification came 0.800 ms after it. The server had
already sent the bytes needed for those five replies. A client
timestamp alone cannot identify that situation.

This uses the original clock brackets, a common realtime offset,
one outstanding response per socket and the stamp from the final
nonempty receive. It cannot identify the thread running at 700 ms,
attribute earlier delays or explain another binary. Moving one stamp
in memory until its lower bound is one nanosecond past the cutoff
changes only its classification. The missed gate stays failed.

## Checks and limits

[Python](cutoff.py) takes the minimum over all eight clients at
each round. [Lean](Cutoff.lean) independently takes the maximum of
eight first violations on every traced order. The proof propagates
each client's lower bound to its last attempt by induction. It
assumes the waiter cannot finish before at least one such attempt.
This depends on full occupancy, no independent departure and
protecting incomplete requests. The [trace checks](../split.py)
verify replies, prefix attempts and the absence of earlier announced
closes. They cannot prove when the listener saw a prefix.

[TLC](Cutoff.tla) explored 223 states for two owners, two sleeps
each and an instantaneous handover. Acting on one delayed owner,
skipping a sleep and evicting an active owner all produced
counterexamples. The model abstracts the socket and worker steps.
It proves no scheduler bound. The [offline tests](test_cutoff.py)
also move one verification across the threshold, check equality and
allow the leading client to change.

Run from the repository root with the pinned TLC jar in TLC_JAR.
These checks verify the diagnosis. Use the [original commands](reply_spare.md#repeat)
for the two admission verdicts. Both exit 1. See the separate
[client timestamp checks](cutoff_receipts.md) on this binary.

```bash
m=bench.blood.current_refill.global_watch
python -B -m "$m.cutoff"
python -B -m unittest "$m.test_cutoff" "$m.test_close_paths" "$m.test_split_history" "$m.test_receipt_budget"
```
