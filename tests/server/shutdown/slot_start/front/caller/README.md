# Does starting the listener on a pool thread help the front client?

## Contract and decision before capture

Keep the [borrowed listener contract](../../../../../../spec/SHUTDOWN.md#when-is-a-listener-ready).
All slots must register and belong to the aggregate before any accept.
The host must own the returned task through drain. No worker waits for
another handler to release it. Retain the existing [first-client
comparison](../PLACEMENT.md), with both queue sizes, both reader
placements, five warmups, 25 measured cycles and both process orders.
Every queued GET needs the exact HTTP/1.1 reply and EOF.

The .NET host normally invokes the listener on its main thread. What
if it schedules the same call on the thread pool? The publishing thread
can then become available for dispatch when the call returns. That may
change which continuation gets to the front of the queue. It costs an
extra hop before the first accept. Charge that time to the client.

Measure from the host decision, retaining the subsequent call boundary,
accept, session, handler, write, checked reply and last handler.
Use an artificial delay before the call to challenge both timers.
Report server and client CPU separately and keep reader scheduling
visible. Compare each candidate with two direct processes using the
existing rule that both gaps must exceed their spread. Recommend a
change only for a repeatable earlier full-queue reply without loss of
dispatch progress or ownership. Keep launch failures and tail costs.
