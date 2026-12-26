# Can the probe and all eight uploads finish?

The [original wave](../../../resident/measure.py) waits for eight grants
and a separate `/free` reply before sending bodies. The [eight-worker
driver](../) moves that GET before the last grant. It observes 4 MiB
free. It cannot directly observe zero free credit after grant eight.

[Headroom.tla](Headroom.tla) checks one wave. The [adapter](../../../../../../../src/rattle/checks/soak.rs)
shares a 32 MiB budget. [Worker::serve](../../../../../../../src/rattle/src/shutdown.rs)
holds a worker while the [buffered path](../../../../../../../src/rattle/src/lib.rs)
reserves 4 MiB, writes 100 Continue and waits for the body. `Grant`
includes the reservation and write. `Observe` counts the client receiving
the grant. `Probe` takes a worker and records free MiB (33 means pending).
Receiving that reply and releasing its worker can occur in either order.
`Send` permits one body after all grants and the probe reply. `Finish`
groups successful upload output, refund and worker release.

TLC checks occupancy, credit, order and eventual completion. Weak fairness
of `Step` excludes stalling forever with work enabled. Every step advances
a finite counter or one probe event. Assume interchangeable workers,
parked idle sockets, successful I/O and no competing work, timeouts or
cancellation. The model omits later GETs, identities, deadlines and RSS.
The [Lean bound](../../Headroom.lean) covers simultaneous ownership only.

Run from the root with the pinned TLC jar in `TLC_JAR`.

```sh
python -B -m bench.soak.rattle.worker_recovery.room.eight.model.check
```

| Workers | Probe after grant | Distinct states | Result |
| ---: | ---: | ---: | --- |
| 8 | 7 | 86 | Complete |
| 9 | 8 | 137 | Complete |
| 8 | 8 | 45 | Expected deadlock |

The last run restores the original order with eight workers. All eight
grants have arrived. No worker can serve the GET and the driver withholds
every body. The check requires that specific deadlock. A real timeout
can break the wait by failing a request.
