# What does a preparation interval buy?

The old server A has accepted a connection with part of a GET. A second
GET waits in the borrowed listener's queue. Can the new server B reply
to the second client while the original client still has time to finish?

[Handover.tla](Handover.tla) finds both outcomes. Run the checks from the
repository root with Java and the pinned TLC jar.

```sh
TLC_JAR=/path/to/tla2tools.jar python -B tests/server/shutdown/handover/model/check.py
```

| Trace | What the clients see |
| --- | --- |
| Prepare → TakeB → ReplyB → Send → Admit → Finish | B serves the queued GET. Then A admits and answers the first GET during preparation. |
| TakeA → Prepare → Settle → Send → Admit → Finish → Stop → Retire | A had already taken the second connection. It replies on that connection while the first client finishes sending but loses admission to stop. |

The checker asks TLC to disprove the impossibility of overlap and the
guarantee of a reply merely from completing a send. Both counterexamples
use the ordinary model. A longer preparation interval can leave room
for admission. It cannot guarantee the scheduler runs that step in time.

## What the model checks

[Server.cs](../../../../../src/csharp/Server.cs) separates cancellation of
accepts from cancellation of head admission. `Prepare` abstracts the
effective end of accepting and the arming of the preparation timer. An
accept that already won the race (`TakeA`) belongs to A even when its
completion (`Settle`) reaches a worker later. A cancellation request
by the host alone cannot establish that all such races have settled.

## What if the timer wakes early?

An explicit `Stop` can skip or cut short preparation. The model records
that signal separately so a timer callback cannot take credit for a host
decision. Only `Tick` advances elapsed time. An early `Deliver` leaves
the remaining budget unchanged and rearms the timer. At zero, other
actions may still run before delivery.

| TLC 2.19, one handover | Generated states | Distinct states |
| --- | ---: | ---: |
| Preparation or direct stop, including early stop | 4,037 | 1,241 |
| Only the preparation timer can start drain | 2,352 | 763 |

Both searches check deadlock and seven obligations. The handover finishes.
A GET still queued when A gives up accepts reaches B. Repeated signals
cannot extend either timer. A admits no new request during drain.
A can abort an admitted request only after grace expires. Five deliberate
changes break these rules by stealing a queued GET, admitting after stop,
aborting early, or resetting the preparation or grace timer.

The two additional rules check the phase changes themselves. Checking
only for an abort would miss an early transition with no active handler.

| Rule | Mutant | Counterexample with both ticks remaining |
| --- | --- | --- |
| `DrainStart` requires explicit stop or elapsed preparation | `earlyPrepare` starts drain at the first wake | Prepare → Deliver |
| `Expiry` requires elapsed grace even after explicit stop | `earlyGrace` expires grace at the first wake | Stop → Deliver |

## Bounds and assumptions

There are two connections, two server generations, one handover, two
ticks per timer and at most one repeated signal per timed phase. Each
timer can wake early once before each tick, twice in all. The
client holds the last byte until preparation or stop. Weak fairness of
`Work` excludes permanent stuttering while a step remains enabled.
Steps advance through finite stages, so this assumes eventual scheduling,
including a working replacement and timer delivery. There is no elapsed
time bound. The model ends with both connections accounted for and
admission closed. It abstracts away earlier process return when all
workers have already exited.

The model omits timer failures, setup failures, callback registration order, transport
errors, phase timeouts, pipelined successors and uncooperative handlers.
It combines a successful write with delivery. The [socket tests](../)
exercise concrete schedules. No refinement proof connects the model
to .NET, the kernel or the public server API.
