# When can buffering hide a duplex stall?

[Overlap.tla](Overlap.tla) starts after the request head. It follows the
[overlap client](../wire.py) with three units of
upload and three of response data. The client waits for the first response
unit, sends its whole body, then resumes reading. Each direction has a
separate bounded FIFO. A send completes on enqueue, before the other side
necessarily reads it.

Run from the repository root with Java and the pinned TLC jar.

```sh
python tests/server/duplex_progress/model/check.py ../scratch/tla2tools.jar
```

| Server rule | Upload / response capacity | TLC result |
| --- | --- | --- |
| Drain and write independently | 1 / 1 | Progress in all schedules under weak fairness, 24 distinct states |
| Drain the upload before writing | 1 / 1 | Deadlock at the start. Both peers need input. |
| Write all response data before draining | 1 / 1 | Deadlock with upload unit 1 and response unit 2 queued |
| Same write order | 3 / 1 | The whole upload fits. The client resumes reading. 21 states. |
| Same write order | 1 / 2 | After the first read, the remaining response data fits. The server starts draining. 21 states. |
| Allow the terminal chunk before the upload drains | 1 / 1 | TLC violates `Boundary` at the fourth response write. |

At the second deadlock the client needs room for upload unit 2. The server
needs room for response unit 3. Either larger window hides that dependency.
The [checker](check.py) checks both failure types and the counters at each
deadlock, so an unrelated stall cannot satisfy the control.

`FIFO` checks capacity and the exact sequence of units in flight. The
terminal chunk must follow all response data and a completed upload drain.
Only delivery of that chunk with both queues empty permits terminal idling.
Weak fairness of the combined work action suffices because each step
transfers a unit into or out of a queue, at most 14 steps in all.

This checks a local completion policy for one successful HTTP/1.1 exchange.
The model assumes reliable delivery and ignores headers, transport timing,
timeouts, cancellation and EOF. Its units have no fixed byte size. The
result establishes neither a real socket window nor a runtime deadline.

## Who owns the payload after upload EOF?

[Lease.tla](Lease.tla) starts with one blocked write. The upload ends
early. The peer waits for a visible rejection before it reads again.
[Lease.cs](../Lease.cs) holds that write across cancellation, then lets
it succeed. The signal asks the transport to stop. Only write completion
returns the buffer, and only then may the server publish rejection.

The same command checks four schedules. With cancellation, TLC checks
six states through release, rejection and the peer's next read. Omitting
the signal deadlocks. A transport that still needs a peer read after the
signal also deadlocks. Publishing on the signal violates `Ownership`
while the transport still holds the buffer.

Progress assumes weak fairness of peer and server work and of transport
release. The transport must be able to complete after cancellation without
another peer read. The C# test supplies this step explicitly. This model
does not require a particular write result or bound the delay.

## Can a producer catch a failure and still finish the reply?

[Join.tla](Join.tla) starts after the response head. One reader and
one writer each finish once, with success or failure. A successful read
here means complete input. Either callback may still succeed while its
sibling fails. The outer producer ignores errors and asks to finish.
The model tracks which failure occurred first independently of the
value stored for the completion decision.

| Policy | Result |
| --- | --- |
| Wait for both callbacks and keep the first failure | 15 distinct states. Ownership, completion, first cause and eventual publication hold. |
| Publish on reader return | The writer can still be running. |
| Forget a caught failure | The server can publish a terminal chunk after a callback failed. |
| Replace the first failure with the second | A secondary failure can mask the original cause. |

Weak fairness applies to the combined work action. Each callback
finishes in one step, and publication is the only remaining step
after both finish. The model assumes the callbacks can return. It
does not model the time to interrupt a socket or an application loop.

The [TCP code](../../../../src/rattle/src/duplex.rs) uses a shared
first-failure cell, interrupts the socket and joins the writer.
[The peer](../rattle_checks.py) checks both callback errors after a
complete upload and checks that an interrupted read does not turn a
writer failure into a rejected request. The [completion contract](../../../../spec/DUPLEX-RESPONSE.md#what-does-rattle-guarantee)
uses the resulting failure bits. Their correspondence to the model
is tested and reviewed, with no proof of the thread runtime.
