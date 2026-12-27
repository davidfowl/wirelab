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
