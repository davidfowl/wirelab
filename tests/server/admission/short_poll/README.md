# Can we spare idle peers without making a burst wait a second?

[One claim every 100 ms](../batch_limit/) spared idle peers for one
arrival. It also left 29 of 64 burst arrivals waiting at least a second
for acceptance. In [#228](https://github.com/davidfowl/wirelab/issues/228)
we keep the one-claim limit and ask for **one earlier poll after success**.

On a disposable .NET 11 build the [watcher](run.py) requests 10 ms
until the next poll after a successful swap. It returns to 100 ms after
a negative poll, an empty scan, a failed selection, a pending retirement
or a watcher restart. Each successful claim earns only one short timer.
The minimum idle age stays at 100 whole millisecond ticks. The existing
32-candidate search, continuation and worker input recheck stay intact.
A successful swap can still leave a worker reading the same connection.

## One missed deadline

**Stock missed the isolated admission gate in the fourth block.** The
waiter verified its reply in 1,061.623 ms. The [original requirement](../../../library/idle_slots.py)
is strictly under one second. The server accepted the connection in
83.455 ms. Most elapsed time came after acceptance.

| Milestone | ms since connection attempt |
|---|---:|
| Client records send completion | 0.529 |
| Watcher logs positive poll | 3.337 |
| Original worker releases slot 2 | 83.180 |
| Worker accepts waiter on slot 2 | 83.455 |
| Worker enters RespondAsync | 390.214 |
| Worker returns from RespondAsync | 1,055.666 |
| Client verifies GET | 1,061.623 |

The [markers](../busy_probe.py) bracket the application call. They
cannot isolate transport, handler or scheduling cost. The kernel may
deliver bytes before the worker records completion. We retain both
clocks without requiring one completion order.

## Live admission with 128 silent clients

Four fresh processes per row, reversing pair order by block. All
original peers were eligible. All arrivals sent before the first
positive poll. Burst clients sent the first byte of another GET to
hold their slots. Times start before each arrival's connection attempt.

| Arrivals | Policy | Displaced per launch | Positive polls | Median accept ms | Median verify ms | Max verify ms |
|---|---|---:|---:|---:|---:|---:|
| 1 | Stock | 16 | 1 | 14.944 | 45.335 | 1,061.623 |
| 1 | Short | 1 | 1 | 35.886 | 68.142 | 120.136 |
| 16 | Stock | 16 | 1 | 53.546 | 59.963 | 642.770 |
| 16 | Short | 16 | 16 | 134.840 | 147.565 | 303.512 |

[All 136 replies](idle.json) arrived. The short watcher spared 60
original peers across the four isolated arrivals. In bursts it had
higher median waiter latency and used 16 scans. All 64 burst replies
per arm arrived within one second. That line is a comparison for bursts.
The previous fixed-policy run used different builds and host conditions.

The [saved replay test](test_report.py) checks the short arm at each
positive poll boundary. Every claim released and a waiter filled that
vacancy before the next positive poll or final observation. All 60
inter-poll gaps followed successes. They ranged from 10.449 to 32.199 ms
with a median of 12.594 ms. This includes scan work and scheduling.
Negative polls are unlogged. New runs have no hard 10 ms timing gate.

## When can a faster timer lose?

[Lean](Policy.lean) assumes exact timers, negligible scan time, enough
eligible peers, one continuous watcher and immediate settlement for
the ideal case. The nth claim occurs at 100 + 10(n − 1) ms, compared
with 100n for a fixed one-at-a-time policy. That means 16 scans by
250 ms instead of two. The timing result has no wall-clock guarantee.

Suppose the first retirement is still outstanding at 110 ms and
resolves at 120. The short poll finds it pending and resets the timer.
The next opportunity comes at 210 ms. Fixed polling could claim at 200.

[Scripted listeners](Schedule.cs.in) advance one virtual millisecond
at a time through at least 300 ms (up to 400 ms) and check each admission, displacement,
completed response and shutdown. The full 128-slot listener has the
following last admission times and totals.

| Arrivals | Stock ms | Short ms | Retired stock / short |
|---|---:|---:|---:|
| 1 | 100 | 100 | 16 / 1 |
| 2 | 100 | 110 | 16 / 2 |
| 16 | 100 | 250 | 16 / 16 |
| 17 | 200 | 260 | 30 / 17 |

With two slots both policies have budget one. Holding the drain until
111 ms reproduces the 210 vs 200 ms reversal. A negative poll at 110
or a second slot aged 99 ticks also delays the short policy until 210.
At exactly 100 ticks it admits at 110. These schedules connect the
handwritten model to the listener through a simulated transport. They
leave the compiler, real timers and concurrent socket behavior unproved.

The reversal repeats. With two occupied slots, one waiting client
remaining and a second eligible peer, the short watcher tries at 110,
210, 310 ms and so on. Stock tries at 200, 300, 400 ms and so on.
Every poll that finds the first retirement pending waits another 100 ms.
Lean proves which poll is the earliest possible for **any** resolution
tick. If release becomes visible on ticks 101–110, 201–210 and so on,
short saves 90 ms. On the other ticks after 100, it costs 10 ms.
This describes phases of exact timers. It gives no probability of either
outcome on a real host.

The [script](simulation.py) checks both listeners at nine boundaries.
We finish the first drain after the named tick's callbacks, so completing
at 109 makes release visible at 110. Completing one tick later changes
the short listener's second admission from 110 to 210 while stock stays
at 200. The script sends all 18 observed second admission times to Lean.
The simulation assumes immediate replacement on release.

The [altered builds](mutations.py) keep the expected listener schedules
fixed. Removing the short timer fails the two-arrival burst at 110 ms.
Forgetting to reset the timer on a negative poll fails at 120. Lowering
the idle floor to 99 or skipping the outstanding-retirement check fails
the respective two-slot schedule at 110.

## Does it keep busy connections working?

**No. Keep the current policy and [#4](https://github.com/davidfowl/wirelab/issues/4)
open.** Each arm ran 16 launches of 128 incumbents with 41 GETs each.
The initial GET and first follow-up precede requested 30 ms pauses
before follow-ups 2–40. A separate waiter starts after a requested
200 ms. The split driver sends the next GET's first byte early.

| Policy | Verified | EOF | Unattempted | Waiter replies | Waiters ≥1 s |
|---|---:|---:|---:|---:|---:|
| Stock | 83,926 | 3 | 39 | 16/16 | 14 |
| Short | 83,962 | 1 | 5 | 16/16 | 16 |

[All four losses](busy.json) were whole GETs on the threaded driver.
The worker logged cancellation of its idle read before the client
attempted the next GET. Times below are ms from the server idle stamp.
The interval from verification to attempt is a different clock interval
from the server's idle age. To take one example, stock client 41 paused
38.069 ms, but the worker had already waited 95.295 ms by verification.

| Policy | Block | Client | Follow-up | Previous verified | Swap logged | Canceled read | Next attempt |
|---|---:|---:|---:|---:|---:|---:|---:|
| Stock | 1 | 41 | 22 | 95.295 | 121.793 | 132.096 | 133.364 |
| Stock | 3 | 47 | 23 | 33.793 | 135.444 | 136.503 | 137.048 |
| Stock | 4 | 21 | 36 | 59.144 | 111.336 | 113.480 | 129.198 |
| Short | 3 | 73 | 35 | 0.760 | 109.909 | 111.209 | 119.080 |

Each policy also claimed one connection that verified another reply.
The short watcher had one unmatched claim in split threaded block 4.
[Client 2](terminal.json) verified all 41 replies before the poll.
The scan saw 331 ticks of idle time. No follow-up remained. The
[separate check](terminal.py) leaves the original incomplete verdict in
place. No short launch recorded a second incumbent claim, so the losses
cannot isolate the effect of the shorter follow-up timer.

Medians of four launches per cell. CPU includes observation and p99
is the median of per-launch incumbent reply percentiles. Ten busy
launches recorded throttling. Replay includes client pause percentiles,
server allocations, peak RSS including startup and throughput. The
small sample, shared CPUs and unequal work preclude a speed ranking.

| GET / driver | Policy | Client CPU ms | Server CPU ms | Reply p99 ms | Waiter verify ms |
|---|---|---:|---:|---:|---:|
| Whole / threads | Stock | 1141 | 1305 | 75 | 959 |
| Whole / threads | Short | 903 | 1139 | 94 | 1174 |
| Whole / loop | Stock | 778 | 1005 | 35 | 1222 |
| Whole / loop | Short | 1078 | 1282 | 260 | 1549 |
| Split / threads | Stock | 1615 | 1687 | 365 | 1767 |
| Split / threads | Short | 1504 | 1698 | 293 | 1575 |
| Split / loop | Stock | 928 | 1263 | 46 | 1318 |
| Split / loop | Short | 764 | 875 | 106 | 1249 |

## Did it happen again?

Another 48 launches at [3e8a2a5](https://github.com/davidfowl/wirelab/commit/3e8a2a5594ad2a6fd63fe2bd98611b0b54cf3d7d)
used CPU 2 for clients and CPU 4 for the server. The [idle replay](integration-idle.json)
passed. Both policies verified all 68 arrivals. Across four isolated
arrivals stock displaced 64 peers and short displaced four. Across
four bursts of 16 both displaced 64. Median burst verification was
56.833 ms for stock and 129.222 ms for short. The earlier isolated
deadline miss remains in the first capture.

The [busy replay](integration-busy.json) still failed. All 32 waiters
verified their replies. Fourteen of 16 stock waiters and 15 of 16 short
waiters took at least a second. Stock verified all 83,968 incumbent
GETs. Short verified 83,941, lost one and left 26 unattempted.

**Why does the shared report say unknown?** The blocking driver checks
for an empty byte string. The [event-loop driver](../drivers/event_loop.py)
calls `readuntil` for the header. On follow-up 14, client 11 got an
`IncompleteReadError` with zero bytes and no expected length. The
[separate replay](loop_loss.py) checks that exact Python 3.12 diagnostic
and the [worker history](integration-loss.json). It rejects partial
headers and short bodies. This leaves the original failure and its
classification intact.

| Event | ms relative to the next GET attempt |
|---|---:|
| Client verified preceding reply | −138.520 |
| Watcher recorded successful claim at an idle age of 107 ticks | −10.895 |
| Worker logged read cancellation | −1.852 |
| Worker logged receive shutdown | −0.410 |
| Client recorded return from drain | +0.710 |
| Client reported empty read | +7.124 |
| Waiter accepted on the same slot | +15.475 |

Lean checks that the claim interval fell between verification and the
attempt. Python checks the slot and event ordering. The client drain
does not timestamp delivery. This was the launch's first and only
retirement. The follow-up timer could not have caused that selection.

## Replay the captures

Run in Bash from the repository root. Linux captures used cf243e9,
Python 3.12.14 and .NET SDK 11.0.101. Both original reports **exit 1**
after checking their evidence. The inherited report calls the short
arm single. The idle deadline miss and busy losses are separate failures.

```bash
source env.sh
export DOTNET_PROCESSOR_COUNT=2
d=tests/server/admission/short_poll
m=tests.server.admission.short_poll
lean -DwarningAsError=true "$d/Policy.lean"
python -B -m unittest "$m.test_report" tests.server.admission.batch_limit.test_{idle,report} tests.server.admission.driver_retirement.test_{loss,order,report,survivors}
python -B -m "$m.simulation"
python -B -m "$m.mutations"
python -B -m "$m.report" idle "$d/idle.json"
python -B -m "$m.report" busy "$d/busy.json"
python -B -m "$m.report" idle "$d/integration-idle.json"  # exits 0
python -B -m "$m.report" busy "$d/integration-busy.json"  # exits 1
python -B -m "$m.loop_loss" "$d/integration-busy.json" "$d/integration-loss.json"
```

For new measurements choose two allowed CPUs, client then server. Run
sequentially with exclusive access to the example port. Keep raw data
outside the checkout. Inspect both exit codes.

```bash
out=$(mktemp -d)
for kind in idle busy; do
  python -B -m "$m.run" "$kind" --keep "$out/$kind" --cpus 2 4
  python -B -m "$m.report" "$kind" "$out/$kind"
  echo "$kind exit $?"
done
python -B -m "$m.terminal" "$out/busy" > "$out/terminal.json"
python -B -m "$m.loop_loss" "$out/busy/results.json" "$out/busy" > "$out/loss.json"
```

The [paired harness](../batch_limit/) rebuilds each workload separately.
Only Http11.dll differs among the five hashed inputs within a pair.
Raw replay reconstructs worker and client joins. Saved replay trusts
extraction for omitted events and initial ownership. The terminal
extractor only retains single-candidate peers with all 41 client replies
and server completion logs ending by the candidate marker. The compact
histories trust the extractor's client indices and
completeness of the poll log. The supplemental loss check covers only
a single retirement on a whole GET that handed its slot to the waiter.
A new run can produce an empty supplement.
