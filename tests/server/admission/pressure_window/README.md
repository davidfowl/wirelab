# When should extra idle time expire?

[Issue #223](https://github.com/davidfowl/wirelab/issues/223) asks whether
a waiter can make progress while a reusable connection keeps sending
requests. A temporary grace period admits a waiter sooner than the
[permanent post-reply floor](../reply_floor/) in one repeatable case.
**Keep stock.** The temporary policy still delays admission, and the
initial live comparison never selected an incumbent with another GET left to
send. It cannot establish whether grace prevents [earlier losses](../driver_retirement/).

## A clock shared by the queue

The [experiment](variant.py) changes a disposable copy of the C# watcher.
The first positive outer poll starts a clock. For the next 500 whole
millisecond ticks an idle slot that has completed a reply needs 300
ticks of idle time. A silent slot always needs 100. At elapsed tick 500
both need 100. A reply changes the idle stamp without extending grace.
The watcher drops a saved search page from the higher floor at this
transition so previously skipped candidates can compete again.

A negative outer poll or a new watcher resets the clock. A failed
selection or an inner queue check does not. Two different waiters can
share the same clock if the watcher never observes the gap. Slot reuse
clears reply history. The existing batch budget and worker rechecks stay
in place. These thresholds are local policy.

[Scripted sockets](Schedule.cs.in) run the listener with one slot.
Each cell gives the virtual time when the waiter gets a verified response,
measured from listener setup. Timers precede input at a tie.

| Inputs in ms | Stock | Permanent | Temporary |
|---|---:|---:|---:|
| Silent | 100 | 100 | 100 |
| Reply at 0 | 100 | 300 | 300 |
| Reply at 1 | 200 | 400 | 400 |
| Replies every 150 from 0 through 1050 if still open | 100 | 1400 | 600 |
| Replies every 75 from 0 through 600 | 700 | 900 | 700 |
| Same, waiter arrives at 199 | 300 | 1400 | 700 |
| Replies at 0, 150, 300, 450, 501 | 100 | 900 | 700 |
| Replacement at 450, next waiter at 499 | 600 | 800 | 600 |
| Same, next waiter just after poll at 500 | 600 | 800 | 800 |
| Vacancy across poll at 500, refill and waiter at 550 | 650 | 850 | 850 |

In the last three cases another peer queues at zero, the incumbent
leaves voluntarily at 450 and the replacement replies immediately on
admission. In the last case that replacement closes, leaving a vacancy.

[Lean](Window.lean) proves reset and nonrenewal, the eligibility rule
and the first opportunity at tick 600 for the 150-tick stream with at
least three follow-ups. With seven follow-ups the permanent floor first
allows selection at 1400. At a 75-tick cadence even stock can miss every
poll while replies continue. At the sixth poll, grace has expired,
but the last reply at 525 is only 75 ticks old. The eighth follow-up
replies just after that poll at 600. `afterFastStream` proves that the
first eligible polls are then seven, nine and seven respectively.
The scripted listener checks all three admissions to the millisecond.
The arbitrary-horizon example abstracts away request quotas. The model
assumes monotone ticks, a fresh sweep and, for these examples, ideal
100-tick polls. It proves age eligibility only. The executable schedules
exercise the hand translation to C#, leaving compilation, concurrency,
delayed timers and multi-page searches outside that check.

## Live loopback

We reused [the paired harness](../batch_limit/) at f94744e. Each cell
has four fresh launches per policy, reversing order by block. All 128
incumbents request 41 replies each, with requested 30 ms pauses before
follow-ups 2–40. Split sends the next GET's first byte early. A waiter
starts after a requested 200 ms. All 32 launches confirmed queue pressure.

Medians across launches in milliseconds, except the last column.
Accept and verify start at the waiter's connection attempt. Pause and
reply are incumbent p99s. Process CPU includes instrumentation.

| GET / driver | Policy | Accept | Verify | Pause | Reply | CPU client / server | Replies/s |
|---|---|---:|---:|---:|---:|---:|---:|
| Whole / threads | Stock | 1028 | 1028 | 61 | 23 | 820 / 1311 | 2500 |
| Whole / threads | Temporary | 1035 | 1035 | 40 | 13 | 622 / 1013 | 3062 |
| Whole / loop | Stock | 1094 | 1094 | 36 | 8 | 517 / 625 | 3625 |
| Whole / loop | Temporary | 1464 | 1465 | 41 | 222 | 636 / 1006 | 2943 |
| Split / threads | Stock | 1118 | 1119 | 84 | 25 | 887 / 1106 | 2946 |
| Split / threads | Temporary | 1547 | 1547 | 265 | 145 | 1129 / 1263 | 2664 |
| Split / loop | Stock | 1733 | 1733 | 204 | 329 | 1154 / 1428 | 2369 |
| Split / loop | Temporary | 1325 | 1325 | 84 | 83 | 672 / 805 | 3191 |

[Busy results](busy.json) retain all 83,968 verified incumbent replies
per policy, zero failed or unattempted, and all 32 waiter replies.
15 stock and 16 temporary waiters took at least a second. The isolated
silent deadline does not apply here. Client pauses of at least 100 ms
numbered 1,163 and 1,254. Seven launches recorded throttling. The
temporary watcher logs one extra event per positive poll. With shared
CPUs, variable scheduling and few pairs, these costs do not rank policies.
Replay also reports peak RSS including startup and server allocated bytes.

**Busy replay exits 1.** Stock selected no incumbents. The temporary
watcher selected eight in block three, split loop. All eight had finished
41 server writes before their idle marks and verified 41 replies before
the poll. No subsequent attempt exists for the original survivor check.
We keep all eight unmatched in that check. A separate terminal join
records their ages of 138–141 ticks at pressure age 1176. Candidate logs
came over 230 ms after the scan sample. Using log time for eligibility
would hide the distinction between the two floors. Of 179 positive
scans, 102 reached at least 500 ticks. Logs omit negative polls and
watcher restarts, so replay cannot establish why an anchor changed.

Replay counts a retirement after the final reply against the same
16-claim poll budget as a retirement followed by another request.
The same client cannot have completed all 41 requests and also have
a failed request, even if no worker can be linked to that failure.
Both altered records used to pass these consistency checks. Rejecting
them leaves the original eight unmatched retirements unchanged.
The [saved checks](test_report.py) pass the eight original anchor, scan
and idle timestamps to Lean. For each, Lean checks the reported pressure
age, idle age, required floor and eligibility. Three synthetic cases at
499, 500 and 501 ticks exercise the change of floor. These checks trust
the join between the client and the worker.

[Silent results](idle.json) use 128 eligible peers and one or 16 arrivals
after a 600 ms wait. Both policies displaced 16 peers on one poll in each
launch, preserved the youngest and verified all remaining peers. All
eight isolated waiters met the strict under-one-second target (maxima
152.22 ms stock and 145.70 ms temporary). All 128 burst replies arrived
within 252 ms. This control cannot exercise post-reply grace.

## Repeating on the updated library

The [busy capture](integration-busy.json) at `c653c04` verified 83,968
incumbent replies per policy. All 32 waiters completed and all waited
at least a second. Client pauses of at least 100 ms numbered 396 for
stock and 351 with temporary grace. The temporary watcher made no
selections. Stock made one, in `4-active-threads`. It lacks a matched
follow-up. Only the temporary build has the additional terminal join,
so the reason for that unmatched stock selection remains open. Busy
replay exits 1 even though the reply counts are complete.

In the [silent capture](integration-idle.json) the slowest isolated
replies took 88.100 ms for stock and 130.144 ms with temporary grace.
All 128 burst replies arrived within 237 ms. Replay exits 1 because
stock launch `2-idle-16` recorded only ten of sixteen sends by the
first positive poll. This launch cannot establish what the watcher
would do with the full burst queued at that instant.

The [separate repeat](repeat-idle.json) passed all 16 launches. Every
send marker preceded or coincided with the first positive poll. The
slowest isolated replies took 74.805 ms for stock and 379.672 ms with
temporary grace. The variation between runs precludes ranking them.

## Reproduce on Linux

Use the repository toolchains. Captures used Python 3.12.14, .NET SDK
11.0.101 and separate client and server CPUs on one monotonic clock.

```bash
source env.sh
export DOTNET_PROCESSOR_COUNT=2
d=tests/server/admission/pressure_window
m=tests.server.admission.pressure_window
lean "$d/Window.lean"
python -B -m unittest "$m.test_report" tests.server.admission.batch_limit.test_{idle,report} tests.server.admission.driver_retirement.test_{loss,order,report,survivors}
python -B -m "$m.simulation"
python -B -m "$m.report" idle "$d/idle.json"
python -B -m "$m.report" busy "$d/busy.json"
python -B -m "$m.report" idle "$d/integration-idle.json"
python -B -m "$m.report" busy "$d/integration-busy.json"
python -B -m "$m.report" idle "$d/repeat-idle.json"
```

For fresh runs, choose two allowed CPUs and reserve the example port.
Run sequentially. Inspect both exit codes and retain unsuccessful runs.

```bash
out=$(mktemp -d)
for kind in idle busy; do
  python -B -m "$m.run" "$kind" --keep "$out/$kind" --cpus 2 4
  python -B -m "$m.report" "$kind" "$out/$kind"
  echo "$kind exit $?"
done
```

Each workload builds both policies. Only Http11.dll differs among the
five recorded hashes within a pair. Directory replay rejoins raw events.
Compact replay trusts extraction for client identity, ordinal counts
and omitted events. The newer measurements repeat the original workload
on a different revision. Raw and compact replay agreed on each run.
