# What if input arrives while checking other rooms?

For #303 keep the [natural vacancy](natural_vacancy.md) decision
and the ordinary input check. Before a grouped idle retirement after
a full snapshot, call the same nonblocking readiness test again.
If it reports readiness or an error, dispatch the guest with ownership
intact. If both checks are quiet and the snapshot was full, the owner
may vacate. Do not hold publication locks while polling. With a
vacancy restore the idle guest as before. The reservation stays
held until the owner finishes, including the additional poll.

This is a local policy for the disposable Blood listener. It does
not change HTTP/1.1 response order or the worker handover rule.
A later arrival after the second poll can still coincide with close.
A later vacancy can still coincide with a committed retirement.

## What the check protects

The [adapter](natural_vacancy.py) adds a zero-time poll only to the
grouped voluntary close path. The original reservation, worker path,
capacity and deadlines stay unchanged. The scan reads four arrays in
lock order and remains linear in aggregate slots. The added poll opens
a poll set, registers one peer, samples it and closes the set. Neither
step belongs in the steady request loop.

[Native Rattle](https://github.com/davidfowl/wirelab/blob/94f36137c2de2d5926f0dd1ca7884e75f82a370e/src/rattle/src/room.rs#L1090-L1126)
also checks capacity and excludes a newly readable guest at the last
moment. Its [multi-room experiment](https://github.com/davidfowl/wirelab/blob/94f36137c2de2d5926f0dd1ca7884e75f82a370e/bench/scale/rattle_claim_expiry/adapter.patch#L161-L201)
can transfer a real waiter into another room's held slot, retrying
on contention. Blood leaves demand queued during the reservation.
Both designs separate a capacity snapshot from a socket sample.
This is a source comparison. No Rattle or C# binary changed.

The [native test](test_recheck.py) keeps the six original schedules
and uses a real loopback peer. In a seventh schedule it sends one
byte after a full scan. The tightened fixture requires an actual
readable result without a poll error and reads back `G` on the
dispatched peer. Substituting `Z` fails even though it is readable.
That forces a byte between polls without relying on a lock delay.
The original one-poll path and moving the second poll before the
scan both failed the dispatch assertion. This exercises extracted
code with the [same limits](natural_vacancy.md#results) as before.

[Lean](NaturalVacancy.lean) proves retirement requires two quiet
samples and a full snapshot, and dispatch on a late positive sample
when full. [TLC](AfterScan.tla) interleaves one arrival and one
departure with the two samples and close over 26 distinct states. Omitting the second poll
fails. Two witnesses cover late dispatch and a possible arrival
after the last quiet poll. The model assumes persistent readiness
and one reserved owner. It checks neither fairness nor elapsed time.
[Vigil](../../../../vigil/models/refill_news.vigil) catches the
first-poll-only mutant over 80 states. No build marks were judged.

## First order

All [12 full](recheck-full.jsonl) and [eight uneven](recheck-skew.jsonl)
cases passed with 512 reuses each. With 65 waiters the longest
exchange took 303, 291 and 184 ms for one, two and four watches.
All 84 ordered pairs, three EOF checks, 384 interleaved replies
and [six ordinary and paired gates](recheck-gates.txt) passed.

The [first split order](recheck-split.jsonl.gz) passed 12/12.
Each row covers four launches with median process CPU in ms and
median server high water RSS in KiB.

| Watches | Passes | Worst wait ms | Server CPU ms | Client CPU ms | Peak KiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 4 | 991.704 | 32.20 | 42.70 | 2672 |
| 2 | 4 | 989.987 | 51.26 | 44.77 | 2802 |
| 4 | 4 | 990.643 | 61.70 | 43.97 | 3108 |

The six traces each checked 328 incumbent replies. The first attempted
final suffix came at 986.407–989.527 ms. Another 0.410–2.995 ms
elapsed until waiter verification, including client scheduling.
That first attempt was earlier than in every traced miss in the
[previous experiment](natural_vacancy.md). The added poll is on
idle retirement. These split requests keep seats busy. A passing
order cannot show that the new poll improved the deadline.

## Independent order

The [reverse order](recheck-split-reverse.jsonl.gz) missed five of
12 waits. An independent archive of 4b83e2a0 reproduced the example
digest, original native readiness test and TLC checks. The author
then added exact byte readback after review. The adapter is unchanged.

| Watches | Passes | Worst wait ms | Server CPU ms | Client CPU ms | Peak KiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 2 | 1017.668 | 51.11 | 71.65 | 2684 |
| 2 | 3 | 1031.684 | 67.65 | 74.07 | 2814 |
| 4 | 2 | 1098.122 | 126.23 | 101.42 | 3132 |

Both traced misses were on one watch. The earliest final writes
started at 1015.016 and 1009.694 ms, followed by 2.653 and 4.681 ms
until waiter verification. The measured sleeps alone did not force
either miss. The other three misses were untraced. The fastest run
gave its first finisher a 244 ms head start. Keep the gate open.
These are confined loopback tests of the inherited listener with
the [same coverage limits](README.md#what-happens-to-busy-clients).

## How much could faster admission alone recover?

The [offline audit](test_split_history.py) and an independent tally
agree on 19 saved orders from ten disposable builds, including both
orders here. The paced build has one order. Of 228 launches, 101
missed. The 55 untraced misses among 114 plain launches cannot be
partitioned. Among 114 traced launches, 46 missed.

* In **39 of 46**, all eight clients first attempted their final
  suffix at or after one second. With these attempts held fixed,
  even instant service from that point cannot pass. Earlier server
  exchanges, scheduling and the clients' pauses all affect the attempts.
* In four more, some client attempted the suffix in time but no
  client had verified an announced closing reply by the deadline.
* In the last three, a client had already verified a closing reply.
  All three used four watches. The [vacancy run](natural_vacancy.md#independent-reverse-order)
  had the largest remaining margin at 1.974 ms. The waiter finished
  at 1001.886 ms.

The seven timely-attempt misses include eleven announced closes.
Three launches had more than one. A closing reply alone cannot
identify which seat the waiter used or when it became available.
Read the [server turnover measurements](turnover.md) separately.
The 19 orders share code and a machine and were collected at different
times. These counts describe the retained cases only. The next
place to look is accumulated delay across the 39 exchanges before
the final suffix. Keep the same one-second limit throughout.

### Can one faster exchange rescue a late attempt?

For those 39 late traces, recompute the earliest final attempt over
all eight incumbents after removing one cost from each incumbent
separately. Hold every other duration fixed, including the head
start relative to the waiter. Winners can change between columns.
Count arrivals exactly at the one-second boundary as late.

| Time removed from each incumbent | Earliest attempt still late, of 39 |
| --- | ---: |
| Longest one of the first 39 exchanges | 28 |
| Time above the requested 30 ms in the first 39 sleeps | 17 |
| All 39 intervals from send return to reply verification | 15 |
| All 39 intervals from send attempt to reply verification | 10 |

[Lean](Earlier.lean) checks 312 time partitions and proves the
per-owner bound for savings no greater than the removed duration.
The [audit](test_split_history.py) computes the minima after validating
the traces. An independent tally reproduced all four counts. It is
impossible to rescue the ten cases by eliminating exchange time
alone *on the observed schedules*. Real changes can alter scheduling.
Send and verification include client work. Neither isolates server
time. The 19 orders include no [prefix mirror](prefix_mirror.md)
runs, which test a new attempt to cut repeated work.
No elapsed time is subtracted from any gate.

## Repeat

Use the [previous commands](natural_vacancy.md#repeat) with a fresh
output directory. Add `--recheck` to both `natural_vacancy` builds
and every `vacancy_gate` invocation. Set the store pin to
`77ff68666d9a3a5fb4b08bddc6a88fb0165bb9931d7ca8f7203666b8e7696d9d`.
The gate requires example
`764d545f9ee6bf5731cbb5e61901850356c55062fc05b6c655339af7d97d31a0`.
Keep the same CPU binding, native tools, order and thresholds.

```bash
python -B -m unittest "$m.test_recheck" "$m.test_split_history"
python -B -m "$m.vacancy_gate" --recheck --split "$d/recheck-split.jsonl.gz"
python -B -m "$m.vacancy_gate" --recheck --split "$d/recheck-split-reverse.jsonl.gz" --reverse
```
