# Which process owns the spare connection?

A successful accept belongs to generation A, even if the worker has
yet to place the socket in [the room](../../../../../../src/rattle/src/room.rs).
In the [opt-in handover](../../../../../../spec/ACTIVATION.md) an inherited
listener separates two decisions in [shutdown](../../../../../../src/rattle/src/shutdown.rs).
Preparation closes A's accept gate. The head gate stays open for peers
A already owns until stop, expiry or the last retirement.

## Replay

From the repository root, use Java and the pinned TLC jar.

```sh
TLC_JAR=../scratch/tla2tools.jar python -B tests/server/shutdown/handover/rattle/model/check.py
```

[The runner](check.py) explores [Handoff.tla](Handoff.tla) with explicit
stop available and again with only expiry or last retirement. TLC found
739 and 411 distinct states respectively, with no deadlock. The checks
require exclusive ownership, room capacity, both accept gates, no late
head admission, no early drop, an empty room at last retirement, and
a preparation interval that never grows. Eventually A drains and B
accepts every remaining queued peer.

The runner requires six witness traces on the unchanged model. Four
show why accepting a peer and admitting a request are separate events.

| Trace | Result |
| --- | --- |
| Prepare → Return → TakeNew → Admit | B accepts peer 2 before A admits peer 1. |
| TakeOld → Prepare → Return → TakeNew | B accepts peer 3 while A still owns the in-flight accept of peer 2. |
| TakeOld → Prepare → Hold → Admit → Finish → Promote → Admit | Peer 2 waits outside the full slot, then gains admission during preparation. |
| TakeOld → Hold → Stop → Drop | A may drop the unadmitted spare. B cannot take it back. |

The other witnesses reach expiry and early completion after the last
retirement. Eight controlled changes must fail the named check with the
expected actions in order. They reopen A's accept gate, start B early,
promote into an occupied slot, give B the spare, admit during drain,
renew the interval, miss an in-flight winner or drop a peer during preparation.

## Bounds and assumptions

One old slot with a head in progress, one racing peer, one later arrival,
one head per client, two preparation ticks and at most one repeat.
`TakeOld` and `Prepare` share a lock. `Return` publishes handback, including
after a direct stop. The last tick represents delivery of expiry. `Finish`
abstracts retirement of admitted work. `Done` allows terminal stuttering.
Weak fairness of `Work` excludes indefinite stuttering between these finite,
one-way steps. The model assumes a responsive successor, eventual retirement,
and no unrelated peer failures or independent request deadlines.

The model gives no time bound or delivery guarantee. It omits polling,
descriptor setup, I/O and handler internals. The [shared model](../../model/)
separately checks grace expiry. Neither model establishes refinement of
the native runtime.
