# How long should one expensive batch change where requests run?

## Plan before measurement

The Linux .NET 11 watcher handles fast work itself. At more than
50 µs per operation on average, it queues the rest of the next batch
after the first operation. A single long interval can therefore keep
many later requests moving between threads. Test a bounded history:
share early only when at least three of the last four batches with
inline work exceeded that same threshold. Start each watch with four
empty votes. Time spent queued or descheduled can affect either rule.

Preserve the 200 µs batch budget, blocked-handler takeover and pool
pauses in [the local policy](../../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection).
Keep exactly one owner per ready operation and ordered responses
within a connection (RFC 9112 §9.3.2). No change to the public build.

Keep the [original dispatch test](../DISPATCH.md) at eight independent
probes and a two-second deadline on both builds. Also disable the
standby in the candidate to challenge the blocked-handler check.
Compare six shuffled rounds with two launches of each build, four
active connections, tiny and 64 KiB responses, plus a separate short
response that spends 80 µs in the handler. For a repeatable win on
a workload both candidates must cost at least 10% less CPU per GET
than the cheaper stock copy and beat it by more than the stock spread
in every round. Check throughput, p99, memory and client scheduling
separately, and reject a stall regardless of measured speed.

## Which handoffs change?

Look at [the original loop](https://github.com/davidfowl/wirelab/blob/9624ea8b57ac381f2b9e5a13913d99430c9c2048/src/csharp/SocketWatch.cs#L180-L229).
One item is a ready read or write side. The cost sample is elapsed
ticks, including time spent queueing other sides, divided by the
number served inline. Both policies skip empty samples. Stock moves
its estimate one sixteenth of the way toward the sample. A 16 ms
first sample alone puts the estimate at 1 ms. It then takes 47
zero-cost samples to get below 50 µs on this clock.

[The alternative](build.py) uses a four-bit mask local to each watch
loop, with no new storage on connections. Three heavy samples trigger
sharing from the second side. Two light ones always turn it off.
A takeover starts fresh, whereas stock carries its estimate in a field
on the shared object. This changes both the filter and its lifetime.
In both builds the first side can still run inline while the remaining
sides move to the pool. An active pause or too many blocked threads
can force even the first side to the pool. A batch with only one side
cannot exercise the early handoff.

Pinned Kestrel [chooses the application scheduler](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/SocketConnectionContextFactory.cs#L38-L53)
from an option that [defaults to pool dispatch and warns about expensive work](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/SocketTransportOptions.cs#L85-L96).
Its [HTTP/1 test fixture](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/Http1/Http1ConnectionTestsBase.cs#L30-L51)
uses inline schedulers on both ends of a pipe. That leaves the
multi-socket case open, so test the competing handoff rules with real
sockets and include expensive callbacks. Source and test review only.
Blood has a different poll owner and Rattle shares an epoll set.
Neither uses this .NET selector.

## What the checks reach

- [Votes.lean](Votes.lean) proves the decision table, recovery,
  heavy streak and integer boundary with nonnegative mathematical
  counts. [The executable probe](Control.cs.in) calls both private
  methods on all 16 masks, including no work and five tick values at
  1, 2 and 128 items. The same clock formula as [HandTicks](https://github.com/davidfowl/wirelab/blob/9624ea8b57ac381f2b9e5a13913d99430c9c2048/src/csharp/SocketWatch.cs#L21-L28)
  gives 50,000 ticks here. At two items the first heavy elapsed
  value is 100,002 ticks. This checks [samples](selector.txt) against
  Lean and assumes a monotone clock and no counter overflow.
- [An observer](observe.py) in a separate DLL [recorded](handoff.jsonl)
  a three-side batch with one served inline, mask 15 and 115,521 ticks
  elapsed when the next side went to the pool. Even with logging code,
  this was before the 200,000-tick cutoff. All 4,096 measured replies
  checked. This confirms reachability on the computation fixture. It
  gives no frequency or causal attribution for any timed launch.
- [Dispatch](dispatch.jsonl) used the same two libraries as timing,
  with a separate executable. All 64 independent probes per library
  finished during the wait. Disabling standby in the alternative
  stalled all 16 probes across two synchronous holds. All recovered
  after release. [The check](control.py) requires at least one stall
  in that control, because a callback might already be on the pool.
  These cases check standby progress. They do not force vote sharing.
  Codex root independently rebuilt 6b1cfe01 in another archive. The
  selector picked the same five masks, both libraries completed 8/8
  in the synchronous handler case and disabling standby stalled 8/8.
  The separate builds had different DLL hashes. No claim of binary
  identity across directories or independently repeated timing.
