# What can a drained queue establish?

[Launch.tla](Launch.tla) starts after [RunSlots](../../../../../../../../../src/csharp/Server.cs)
has registered two to five slots and owns their aggregate. No stop,
rollback, peer or clock advance. [AcceptAsync](../../../../../../../../../tests/server/simulation/ListenerTransport.cs)
increments the attempt count before a possible retry. End each worker's
part at that first attempt.

[ScheduleContext.Drain](../../../../../../../../../tests/library/csharp/ScheduleContext.cs)
runs any ready callback before checking the queue again. `Empty` records
the attempted slots at its first locked empty check. Compare the three
[builds](../check.py) under these scheduling assumptions.

| Launch | Where work runs | Distinct states |
| --- | --- | ---: |
| Stored | All workers posted directly to the context | 64 |
| Captured | The owner posts all followers in one context callback | 72 |
| Detached | The pool can post followers across the empty check | 580 |

In both split variants slot zero can run inline or on the context.
Followers await the stored task. The model assumes each queued callback
runs through its first attempt or broadcast before the next dequeue.
A detached owner may publish even before the initial drain begins.

With the pinned jar in `TLC_JAR`, run from the root.

```sh
python -B -m tests.server.shutdown.slot_start.front.first_accept.followers.context.model.check
```

Stored and captured satisfy the [capacity assertion](../../../../../../../../../tests/server/simulation/ListenerSchedules.cs#L39-L66).
For four slots the [runner](check.py) requires two detached traces.
One drain sees just slot zero, the other sees all four. A passing
count alone cannot identify where the owner ran.

All three reach every attempt under weak fairness of finite startup
steps **if the host keeps pumping the context**. Dropping follower 1
instead strands it even with fair scheduling. The initial assertion
never waits for a second drain. The model gives no guarantee about
runtime placement, sockets, shutdown or elapsed time.
