# Did all eight owners lose the same time?

Local #303 policy under RFC 9112 §§9.3.2 and 9.6. Keep started heads
and replies in order. The ninth request must be verified strictly
before one second. Use both orders of the saved [eight-slot comparison](eight_split.md),
[armed handover](armed_move.md), [registration reuse](armed_pressure.md)
and [one-buffer](one_buffer.md) checks. Include every pass, ordinary
miss and traced miss. Use the original binaries' records unchanged.
Do not infer intermediate timestamps for untraced checks.

The earliest possible handover depends on eight paths. For each
owner, count the first 39 follow-ups only. An exchange runs from
attempt through client verification. Excess sleep runs from the
requested 30 ms wake target to the observation after sleep. Omit
the mandatory part of each sleep, intervening driver work and
the last exchange. A common delay requires overlap in **wall time**
across all eight owners, even if they are in different rounds.
Count all exchanging, all late waking and mixed separately.

If a shared interruption within those intervals explains the late
attempts, deleting every such common interval should put at least
one owner below the deadline. Also try removing each owner's whole
exchange time, then separately all excess sleep, taking a new minimum
each time. Keep each owner's lead and all other durations fixed.
A timely attempt can still leave the waiter late. These calculations
do not change any deadline verdict or predict a new schedule.

## How much can a quicker exchange buy?

**Only two of 28** late first attempts move below one second if each
owner saves 10% of its total earlier exchange time. Saving 25% moves
six, 50% moves 12 and deleting every exchange moves 22. Round each
saving down to whole ns. In six cases even this last calculation
leaves every owner late. In five, deleting either all exchange time
or all excess sleep alone is insufficient. These exchanges include
client scheduling and verification as well as network and server
time. A 10% server speedup would not necessarily save 10% end to end.

Of the 31 traced misses, three started a last suffix in time. For
the other 28, no owner had attempted to finish its last request
when the budget expired. Even instantaneous handover at the first
attempt would be late. The 33 ordinary misses remain unattributed.

| Build | Ordinary misses | Traced misses | First attempt late | Still late without common time | Without exchanges | Without excess sleep |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Blood | 2/4 | 1/4 | 1 | 0 | 0 | 1 |
| Rattle | 3/4 | 2/4 | 1 | 1 | 0 | 1 |
| C# | 4/4 | 3/4 | 2 | 2 | 1 | 2 |
| Armed, one watch | 2/4 | 2/4 | 2 | 2 | 0 | 1 |
| Same armed build, 1/2/4 watches | 6/12 | 6/12 | 5 | 2 | 0 | 1 |
| Registration reuse | 8/12 | 9/12 | 9 | 3 | 1 | 1 |
| One buffer | 8/12 | 8/12 | 8 | 7 | 4 | 4 |
| Total | 33/52 | 31/52 | 28 | 17 | 6 | 11 |

The last three columns are separate calculations on the late first
attempts. Compare the Rattle trace at index 1. Its earliest attempt
was at 1054.755 ms. Removing every common interval leaves 1019.134 ms.
Deleting all earlier exchanges gives 994.497 ms, with just 5.503 ms
left to finish. The observed waiter finished at 1060.359 ms. Even
the identity of the first sender can change in that calculation.

Median overlap was 21.479 ms among the 28 late attempts, 2.178 ms
among 21 timely verifications and 1.715 ms among the three remaining
misses. Of 1268.429 ms of overlap across late attempts, 330.310 ms
had everyone exchanging, 65.591 ms everyone late waking and 872.528 ms
both kinds of interval in progress. Overlap may be intermittent.
It cannot identify a common cause. Removing all of it moves 11 of
28 below one second. Restrict that to time after the waiter started
and only seven move. Earlier savings assume a fixed first follow-up
time and waiter start even when the two overlap.

These are small, unequal samples from different runs with tracing
on and off. Preserve the ordinary result, the earlier exchanges and
the [receipt check](waiter_receipt.md) when evaluating a new listener.
Timing only the last handover would miss most failures here.

## Check the calculation

Run on the saved records from 162a93eb. No new traffic is needed.
Use the repository Lean toolchain, Vigil executable and TLC jar.

```bash
m=bench.blood.current_refill.global_watch
python -B -m "$m.coincident"
python -B -m unittest "$m.test_coincident" "$m.test_eight_split" "$m.test_armed_move_model"
```

[Replay](coincident.py) checks both orders with their original
validators. Each traced launch verifies 328 owner responses and the
waiter. [Tests](test_coincident.py) judge the actual offsets against
the same [Vigil policy](../../../../spec/vigil/refill_edge.vigil).
Flooring to ms preserves the strict one-second cutoff. Raw ns still
check event order. The existing [handover model](ArmedMove.tla)
covers wake and donor ownership at its original bounds. It does
not model the client scheduler.

[Lean](Coincident.lean) checks all three signed minima for every
trace. Common subtraction preserves ties and must strictly exceed
the lateness to help. If every path is late after removing its
exchanges, any smaller saving leaves all paths late under the same
fixed-duration assumption. Lean rejects impossible per-path totals
but cannot establish that intervals coincide. Shifting one stream
can erase overlap without changing its totals. The sweep checks
half-open intervals, clock order and overlap explicitly. Reviewer
rattle_watches independently intersected streams from a fresh Git
export and reproduced the totals and late-attempt counts.
