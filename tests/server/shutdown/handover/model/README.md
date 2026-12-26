# What does a preparation interval buy?

The old server A has accepted a connection with part of a GET. A second
GET waits in the borrowed listener's queue. Can the new server B reply
to the second client while the original client still has time to finish?

[Handover.tla](Handover.tla) finds both outcomes. Run the checks from the
repository root with Java and the pinned TLC jar.

```sh
python -B tests/server/shutdown/handover/model/check.py
```

| Trace | What the clients see |
| --- | --- |
| Prepare → TakeB → ReplyB → Send → Admit → Finish | B serves the queued GET. Then A admits and answers the first GET during preparation. |
| Prepare → Send → TakeB → Stop → Retire → ReplyB | The first client completes its send. A closes admission before reading and admitting the whole head. Only B replies. |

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

An explicit `Stop` can skip or cut short preparation. Otherwise the
preparation timer callback (`Deliver`) closes admission. Both ways
start one grace timer. A timer reaching zero makes its callback eligible.
Other actions can still run before delivery.

| TLC 2.19, one handover | Generated states | Distinct states |
| --- | ---: | ---: |
| Preparation or direct stop, including early stop | 1,489 | 491 |
| Only the preparation timer can start drain | 1,316 | 491 |

Both searches check deadlock and five obligations. The handover finishes.
A GET still queued when A gives up accepts reaches B. Repeated signals
cannot extend either timer. A admits no new request during drain.
A can abort an admitted request only after grace expires. Five deliberate
changes must fail the corresponding check. They let A steal a queued GET,
admit after stop, abort early, or reset the preparation or grace timer.

## Bounds and assumptions

There are two connections, two server generations, one handover, two
ticks per timer and at most one repeated signal per timed phase. The
client holds the last byte until preparation or stop. Weak fairness of
`Work` excludes permanent stuttering while a step remains enabled.
Steps advance through finite stages, so this assumes eventual scheduling,
including a working replacement and timer delivery. There is no elapsed
time bound. The model ends with both connections accounted for and
admission closed. It abstracts away earlier process return when all
workers have already exited.

The model omits setup failures, callback registration order, transport
errors, phase timeouts, pipelined successors and uncooperative handlers.
It combines a successful write with delivery. The [socket tests](../)
exercise concrete schedules. No refinement proof connects the model
to .NET, the kernel or the public server API.
