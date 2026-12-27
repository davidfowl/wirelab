# Can .NET 11 precompilation reduce first reply time?

## Expectation before measurement

For [#234](https://github.com/davidfowl/wirelab/issues/234), keep
[borrowed listener ownership](../../../../../../spec/SHUTDOWN.md),
the shipping 128-slot launch and the [cold driver](../cold/). Clients
queue one or 128 GETs before service starts. Require one response per
client with status 200, Date, two bytes and EOF (RFC 9112 §6.3), one
handler entry per request in aggregate and a drained server. Identify
the front handler by Host. No warmup and no work moved to another
listener. Empty queues have no first reply.

Compare Release apphosts from the same sources with server GC and two
processors. Native AOT trades publish time and binary size for less
compilation at launch. Keep the two ordinary JIT batches in each
five-launch rotation, both reader placements and the reverse order.
Use the [existing joint decision](../watch/). Require repeatable
improvements beyond the control spread for send to reply, spawn to
reply and listen to last handler together on both full-queue placements.
Measure server CPU and memory separately from reader scheduling.
This cannot establish a steady-state CPU improvement or a release budget.
