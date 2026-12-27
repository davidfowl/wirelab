# Who wakes the keeper when it closes the last socket?

Eight clients each read a complete response. Stop sends FIN. If the clients
keep their write sides open, the [keeper](../../../../src/rattle/src/room.rs)
retires the sockets at the 100 ms drain deadline. In [#338](https://github.com/davidfowl/wirelab/issues/338)
the keeper then slept until grace expired. Closing each client after EOF
hid this wait because a worker could take the closing socket and signal
the keeper.

The [local rule](../../../../spec/SHUTDOWN.md#why-can-a-drained-listener-still-wait-for-grace)
is to check outstanding work once when the keeper retires the last seat.
The monitor alone decides when to return. An empty room can coexist with
an active handler.

## Reproduce

Build the [native handler adapter](../../../../src/rattle/) at the revision
under test. From the repository root on Linux, run the same command against
each binary. The optional path selects a separate original or changed build.

```sh
(cd src/rattle && bazel build :handler_checks)
python tools/netns.py python -m tests.server.shutdown.quiet.run src/rattle/bazel-bin/handler_checks
python -m tests.server.shutdown.quiet.model
```

The driver starts a new process with two workers and a fresh loopback port
for each row. It requires eight successful GETs, eight Completed events,
300 ms to settle, eight new socket identities and no readable peer before
stop. It checks every outcome total and process exit. All times are ms.

| Mode | Peer action after EOF | Required result |
|---|---|---|
| open | Hold all eight write sides open | Drained before half grace |
| close | Close each client | Drained before half grace |
| hold | Leave eight peers open and a ninth handler waiting for cancellation | One Cancelled event near grace, then TimedOut |

The stop command starts a monotonic clock. One thread observes the last EOF
and samples the adapter's descriptor table every 4 ms until none of the
eight identities remain. Process exit also ends that wait. These are upper
bounds, not observations of the room lock. A separate thread reads the
control pipe. The report timestamp includes queueing and observer scheduling.
The socket walk may finish after the report.

The checks require all eight identities gone by half grace and total child
user plus system CPU below half grace, including startup and the settling
period. This catches a sustained spin on an available CPU. The active
control allows 5 ms early observation tolerance and 250 ms after grace.
Even the 500 ms case allows 150 ms beyond configured teardown. They do not change the portable shutdown checks.

## What the model adds

[Keeper.tla](Keeper.tla) starts at the last due sweep after stop. It explores
zero to two seats, one optional handler, a pending notification or none,
and a worker retiring work before the keeper. It abstracts handler completion
and its notification as one action. Only the keeper has weak fairness.
Neither a new timer nor a client FIN can be relied on to wake it.

TLC checked 26 distinct states. The original wait passes the rest check
but fails progress when the last seat leaves. Rechecking on every empty
round passes progress but fails to rest while a handler stays active.
Declaring success directly on an empty room violates the active-work
invariant. This bounded model omits uploads, worker handoffs, time and
thread joins. Native compilation checks the library's contracts. Neither
check proves that the executable implements this scheduling rule.

## What changed?

[Raw observations](trials.jsonl), Linux x86-64, report time in ms since
stop. The first pair ran stock then changed on CPU 0. The reverse pair
ran changed then stock on CPU 4. Both used fresh loopback ports on a
shared machine that denied network namespaces.

| Grace | Quiet, stock | Quiet, changed | Handler held, stock | Handler held, changed |
|---:|---:|---:|---:|---:|
| 500 | 500.6 / 500.6 | 100.7 / 100.5 | 506.1 / 500.6 | 521.5 / 501.5 |
| 1,000 | 1,000.5 / 1,022.2 | 101.2 / 100.6 | 1,001.1 / 1,000.6 | 1,067.1 / 1,005.4 |
| 2,000 | 2,000.7 / 2,006.4 | 101.9 / 100.9 | 2,000.9 / 2,018.6 | 2,004.8 / 2,005.3 |

Only the six stock open cases missed. Returning FIN put both builds
under 8 ms. Every held handler reported cancellation at or after grace.
Its process used 2.2–16.2 ms of CPU before and 3.0–29.2 ms after.
One changed quiet trial used 68.6 ms, then 4.3 ms on the repeat.
These are checks against spinning, too variable to estimate CPU savings.
The earlier stock run sharing a CPU with compilation also missed all
three open checks. It remains in the file as `shared`.

The stock native verdict came from a cached build whose Rattle sources and
build files matched `48a3ec3f`. At `42e386ec` we [replayed](../../../../evidence/rattle_probe.py)
the [audited](../../../../evidence/check-rattle-plan.py) Bazel actions for
the library through Typing and the unchanged handler through Verdict.
The compiler and dependency outputs were cached, Rattle `3237c149`.
Each row identifies the executable by SHA-256. An independent replay by
`root` from a separate archive of `42e386ec`, using those same binaries,
reproduced the three misses and all nine changed passes. Open reports
went from 500.630 / 1,006.603 / 2,032.268 ms to 108.290 / 100.522 /
100.753 ms. Changed held handlers reported at 500.622 / 1,001.346 /
2,003.465 ms. The reviewer reproduced the model and its three controls.

The cached Blood adapter passed all nine schedules. Its [coordinator](../../../../src/blood/shutdown.blood)
waits for the serving task to finish. [C#](../../../../src/csharp/Server.cs)
awaits the slot tasks and has no Rattle keeper. Its shutdown adapter
does not support this outcomes protocol. We did not run this pair on C#.

### Other checks and remaining gaps

All 24 [shutdown schedules](../../../../conformance/shutdown.py) passed
with same-process restart on the changed adapter. Both builds then passed
134 [outcome schedules](../../../library/outcomes.py) each on one CPU per
build. Earlier changed runs had a broken control pipe while running beside
the shutdown suite and an EOF before the buffered upload reply in an
isolated multi-CPU run. Four alternating runs of the upload and both reply
stop cases passed on each build. Those passes do not explain the failures.
A final run allowing CPUs 0–4 passed all 134 on stock and then on the
changed build.

A subsequent integration check ran the two stop cases concurrently in
both modes against both binaries for ten rounds, reversing submission
order each round. The buffered upload ended before its reply in 5/10
stock and 1/10 changed runs. The reply check raised a broken control
pipe in 4/20 stock and 6/20 changed runs. Both symptoms therefore predate
the keeper change. The upload and reply checks each send two stop commands
to an adapter that reads one. A second command can race with exit.
That would not explain an early EOF while still waiting for a response.
Both observations remain open under [#10](https://github.com/davidfowl/wirelab/issues/10).

Lean rechecked [ListenerDrain](../../../../lean/ListenerDrain.lean) and
[Shutdown](../../../../lean/Shutdown.lean). TLC rechecked Shutdown
(45 states), WaitingRoom (406) and [Room](../../../../tla/check-room.py)
(26,486 for safety, 14,005 for progress), including the four Room controls.
The full repository gate remains separate.

```sh
python conformance/shutdown.py -- src/rattle/bazel-bin/handler_checks --shutdown
python -m tests.library.outcomes --rattle src/rattle/bazel-bin/handler_checks
```
