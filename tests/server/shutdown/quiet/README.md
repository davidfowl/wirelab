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
