# Can a larger worker minimum help release 128 queued slots?

## Decision before measurement

Follow [borrowed-listener startup ownership](../../../../../../../spec/SHUTDOWN.md)
and preserve [the fresh-process comparison](../). In the unchanged
[listener](../../../../../../../src/csharp/Server.cs#L90-L104) all 128
slots await one asynchronously completed task. Allowing two additional
pool workers to start on demand could get work to a free worker earlier,
or increase contention on two CPUs. The host owns this process-wide
setting. The library cannot choose it.

Test a minimum of four versus the ordinary two after clients have queued
one or 128 GETs. Leave the I/O minimum and both maxima alone. Count the
call to configure the pool in the decision-to-handler and decision-to-reply
clocks. Keep the separate Listen boundary to expose work shifted before it.
Check the effective minimum at drain and sample the worker count on return
and after drain. A higher minimum does not guarantee four active workers.

Use the same executable per runtime with server GC, two processors and
no warmup. Each candidate faces two default batches within the same
runtime. Rotate the batches and reverse the order, alternating JIT and
Native AOT. Retain the two reader placements, five launches per batch
and six triples per queue and placement. Require earlier complete front
reply from send and spawn, and earlier last handler from Listen, by more
than both controls' spread on each clock. Also require both front reply
and last handler to improve from the host decision in that same triple.
Judge repeatability on both full-queue placements. Keep CPU, memory,
tail and client scheduling visible. This is a startup experiment only.

Require exact 200, Date, two payload bytes under RFC 9112 §6.3 and EOF
on each socket, one front handler, the expected total calls and drain.
A host that advertises four but omits the setter must fail even when
it returns correct replies. Use the original gate, launch ownership
controls and TLC bounds unchanged.
