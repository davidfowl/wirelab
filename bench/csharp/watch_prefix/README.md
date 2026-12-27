# Does the cost estimate include time spent handing work to the pool?

[Issue #295](https://github.com/davidfowl/wirelab/issues/295) · [Earlier counters](../watch_ledger/)

## Policy before the experiment

Keep [Linux socket ownership](../../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection),
the 200 µs batch budget, pause, takeover and strict 50 µs threshold.
The watcher divides elapsed time by sides executed inline, even if it
also submitted the remaining sides to the thread pool. In a temporary
copy, stop that sample at the first pool submission. Keep the same
end for all-inline work. A batch with no inline work has no update.

Expect some individual updates to switch the next decision. Check that
on a separate observer with the same incoming cost for both calculations.
A switch says nothing about the next batch's size or composition.
Compare two launches of each uninstrumented library in opposite order
on the original store, .NET 11 Release with server GC, four senders,
64 KiB replies, 4,096 checked GETs after 1,024 then 8,192 warmup GETs.
Keep [the existing rule](../early_tier/) for first, later and lifetime
CPU, including both warmups in lifetime. The costlier candidate must
beat the cheaper stock copy by at least 10% and more than the stock
spread. Keep both identical controls and separate client CPU, runnable
wait, p99 and process memory. Reject a stall regardless of CPU.

## What changes in the build?

[SocketWatch.Watch](https://github.com/davidfowl/wirelab/blob/bd5c8d552aa2fb3dab9aadfda16d5c63dfbe01f5/src/csharp/SocketWatch.cs#L216-L232)
sets pool on the first handoff and never clears it in the loop. Therefore
[the candidate](build.py) records only that transition. A pause or the
cap can start a batch already on the pool, in which case the inline
count is zero. No marker runs for that transition. Both builds change
cost at the original site. They keep the strict budget comparison, side
acquisition, standby and pause decisions. Native Blood and Rattle do
not use this .NET watch or its moving average.

The observer uses the original sample and records both calculations
for up to the first 1,024 mixed batches from server startup, including
the seed PUT, warmup, and cleanup before the snapshot. It records
incoming cost at update, inline count, elapsed to handoff and to batch
end, then both new costs. These nanosecond intervals include preemption.
The difference includes the pool submissions and loop exit, and cannot
isolate their CPU. Another watcher may take over while a batch runs.
We do not reconstruct the shared cost history or assume that the
sampled incoming cost determined the current batch. Instrumentation
itself can affect timing. The timed servers have no observer or counters.

[Prefix.lean](Prefix.lean) proves that excluding this suffix cannot
increase cost for the same input and count. It models signed division
toward zero after the integer average. It assumes monotone clocks,
positive count and no overflow. The [existing model](../batch_vote/model.py)
permits any unclaimed ready side to go to the pool. The change selects
among those transitions. [TLC](model.txt) checked 45,625 distinct states
and retained all five failing controls. Its finite three-connection
model allows two sends per connection, strong fairness of collection
and weak fairness of taking, leaving, takeover and stepping. A stuck
handler satisfies the modeled service property. Neither timing nor
runtime progress is verified.
