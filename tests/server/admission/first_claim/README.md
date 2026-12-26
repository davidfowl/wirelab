# Can a listener retire one peer first and still admit a burst?

[Issue #222](https://github.com/davidfowl/wirelab/issues/222) follows
[the fixed one-claim experiment](../batch_limit/). That cap spared
15 idle connections for an isolated waiter, but 29 of 64 burst arrivals
took at least a second to reach acceptance. We tried a smaller first
batch on a disposable .NET 11 build.

## What changed?

When a full listener sees a waiting client, the [existing watcher](../../../../src/csharp/IdleSlots.cs)
can claim one eighth of the eligible slots, clamped to 1–32. The
[variant](run.py) caps the first successful scan at one. After a claim,
the same watcher uses the ordinary budget until its outer poll sees
no waiter or the watcher exits. A failed scan never expands the budget.
The inner queue recheck can abort a scan without clearing this history.
No socket is retained in the new state.

Both builds keep the 100-tick minimum, 100 ms polling interval, 32
candidate probes, sweep continuation, worker recheck and the rule
against selecting a second batch while a retirement is outstanding.
This is [local policy](../../../../spec/CONNECTIONS.md) under
[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5).

## Silent listeners on loopback

Each row combines four fresh launches with all 128 peers eligible.
All arrivals sent before the first positive poll. We held the burst
connections active with the first byte of another GET. Times in ms
start immediately before each connection attempt. Acceptance is a
server observation. Verification includes client scheduling.

| Build | Arrivals | Displaced per launch | Positive polls | Median accept | Median verified | Slowest verified |
|---|---:|---:|---:|---:|---:|---:|
| Stock | 1 | 16 | 1 | 27.105 | 56.102 | 391.539 |
| First | 1 | 1 | 1 | 41.891 | 67.491 | 71.304 |
| Stock | 16 | 16 | 1 | 50.266 | 57.126 | 201.372 |
| First | 16 | 16 | 2 | 118.845 | 118.937 | 127.190 |

[All isolated arrivals](idle.json) met the original strict one-second
target. Every burst reply also came within one second. Burst time is
a comparison, not the isolated admission gate. All remaining original
connections verified a GET. The first policy saved 60 peers across
four isolated arrivals and added one successful poll in every burst.
The four measured gaps between positive polls ranged from 106.549 to
112.858 ms. The saved-data test checks that range for this capture.
General replay checks event ordering. The saved-data test checks settlement.
The scripted listener separately checks exact virtual times.

## Why two arrivals matter

[Lean](Policy.lean) assumes every claim succeeds, each batch releases
its slots and queued clients fill vacancies before the next poll.
Admitted clients stay ineligible. [The saved replay test](test_run.py)
checks settlement and compares cumulative releases and admissions at
20 original checkpoints and 39 new ones against that model. It trusts extracted
events and does not prove that the compiled watcher implements the model.

With two arrivals, the first admission leaves one waiting and 127
eligible peers. A second positive poll can look exactly like the
16-arrival case. A policy using only that bit must make the same choice
in both cases. To finish the larger burst in that poll requires 15
claims, leaving 14 excess vacancies in the smaller burst. Even choosing
eight leaves seven excess vacancies or seven waiting clients. Repeated
watcher restarts can reduce the variant to one claim per poll. The
progress theorem counts successful scans and gives no wall-time bound.

How many more connections can we retire than we need? At 128 slots,
`stockExcess` and `excess` prove the bounds for **any** fixed demand,
number of scans and pattern of watcher restarts under those assumptions.
Stock can displace up to 15 extra peers. Capping the first successful
scan at one lowers that worst case to 14. After the first admission
at most 127 peers are eligible, so a later scan can retire at most 15
for at least one waiter. Both bounds are attained, with one arrival
for stock and two for the variant. The large saving for a lone arrival
translates to just one connection in the worst case.

[Ten scripted listener runs](simulation.py) check these counts on the
compiled .NET library with a manual clock and simulated sockets.
Both builds retire 16 peers for two arrivals. Stock admits both at
100 ms. The variant admits the second at 200 ms. For 17 arrivals both
retire 30 peers, admitting the last at 200 and 300 ms respectively.
Another schedule queues one client after a 16-arrival burst and an empty
poll, then a second isolated client. The stock build admits that last
client immediately using a spare slot at 500 ms. The variant waits for
the 600 ms poll. The test checks admissions and disposals every virtual
millisecond, completes the held requests and drains the listener.

## Does one initial claim keep busy clients connected?

**Keep the shipping watcher unchanged.** Both builds lost replies under
the original workload. The [busy evidence](busy.json) covers 32 launches
with 128 clients each, an initial GET, 40 follow-ups and a separate
waiter after a requested 200 ms. Clients request 30 ms sleeps before
follow-ups 2 through 40. Each row combines four launches. The server
poll and acceptance markers confirmed pressure in every launch.

| Whole GET driver | Build | Verified | EOF | Unattempted | Selections | Pauses ≥100 ms |
|---|---|---:|---:|---:|---:|---:|
| Threads | Stock | 20,924 | 2 | 66 | 2 | 205 |
| Threads | First | 20,959 | 1 | 32 | 1 | 252 |
| Event loop | Stock | 20,992 | 0 | 0 | 1 | 46 |
| Event loop | First | 20,992 | 0 | 0 | 0 | 95 |

The stock event-loop selection survived. All 32 waiters and all 83,968
split GETs completed. Split clients send the next request's first byte
before pausing. This changes the work the server sees. The one-second
silent admission target does not apply to an active listener.

The variant's single loss was client 31, follow-up 8, block 1. The worker
marked slot 32 idle **181.914 ms before** the client verified its reply.
Relative to that mark the retirement decision was logged at 191.902 ms,
receive shutdown at 194.338 ms and waiter acceptance on the same slot at
196.707 ms. The next send started at 212.048 ms. A 30.135 ms client
pause did not protect this connection. Limiting the first poll to one
claim cannot save the client it selects.

Stock lost two threaded connections in block 4. Slot 73 admitted the
waiter. Slot 11 logged release after that admission. Different launches
have different schedules, so we cannot say which clients a smaller
batch would have saved. Four selections are insufficient to infer a
change in loss probability. [Busy progress](https://github.com/davidfowl/wirelab/issues/4)
remains open.

## Repeating against the updated server

At `87df1d5` the [busy repeat](integration-busy.json) verified all
167,936 scheduled GETs across 32 launches and all 32 waiter replies.
The variant selected one connection and it survived. Stock selected
none. The earlier losses remain evidence against both policies.
This run rarely exercised the contested choice.

In the [silent repeat](integration-idle.json) all 136 arrivals received
replies within a second. The report still exits 1. In stock launch
`2-idle-1` the connection completed before the first positive poll,
but the client recorded its send 20,701 ns after that poll. This cannot
date delivery. The 48.407 ms reply passes the service target while
the launch misses the experiment's initial condition. We keep the
launch and exclude it from the model comparison. The other 15 launches
give 19 settled checkpoints.

The [second silent run](repeat-idle.json) met both conditions for all
16 launches. All 20 checkpoints matched the model. The slowest verified
reply took 336.951 ms for stock and 260.238 ms for the variant. The
same placement and tool versions were used for both repeats. None of
these measurements is a bound on the next run.

## Reproduce

Run from the repository root on Linux with Python 3.12, the pinned .NET
SDK and Lean. The [report](report.py) retains the #210 gates, including
failures and incomplete worker evidence. It also checks the first
successful poll cap when all claims can be attributed. Later polls are
bounded by the stock maximum for 128 peers. The compact records cannot
reconstruct per-poll eligibility or every watcher restart.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
d=tests/server/admission/first_claim
m=tests.server.admission.first_claim
python -B -m unittest "$m.test_run" "$m.test_report"
python -B -m "$m.simulation"
python -B -m "$m.report" idle "$d/idle.json"
python -B -m "$m.report" busy "$d/busy.json"
python -B -m "$m.report" idle "$d/integration-idle.json"
python -B -m "$m.report" busy "$d/integration-busy.json"
python -B -m "$m.report" idle "$d/repeat-idle.json"
```

The original busy report exits 1 for the recorded losses and the
integration idle report exits 1 for the incomplete schedule. Reports include
client and server CPU, peak RSS and managed allocations. The busy report
also shows replies per second and p99 pauses and reply times. CPU includes
logging and monitoring. The machine was shared with a compiler build.

For new measurements use two available CPUs and fresh paths outside
the checkout. These captures used CPUs 2 and 4, Python 3.12.14, .NET
SDK 11.0.101 and server source at `10f6daf`. Each workload builds a
separate pair. Only Http11.dll differs among the five recorded files
within each pair. The order reverses every block. The example runs
sequentially under the repository port lock on this host because network
namespaces are unavailable.

```sh
out=$(mktemp -d)
for kind in idle busy; do
  python -B -m "$m.run" "$kind" --keep "$out/$kind" --cpus 2 4
  python -B -m "$m.report" "$kind" "$out/$kind"
done
```
