# Which parts of the C# server compile twice?

## Expected behavior

The [Session comparison](../session_tier/) changed the first tier
and missed all six CPU gates. Before changing any other tier, check
whether stock actually compiles Session again during a short
[store run](../early_tier/). Under the single-flag control, expect
one FullOpts compilation for Session. Keep the request loop IL,
store host, inputs, checks and all other runtime defaults the same.
Report the native JIT diagnostic separately from the prior performance
measurements. Repeated compilation alone cannot justify a change to
the shipping server.

Use two stock processes around a single Session-optimized process.
For each, sample the native JIT time CSV length after the seed PUT
and after each of the two fixed windows. Record only completed rows
at those byte positions. Treat these as visibility boundaries.
Cross-check summaries by method and size, never by an assumption
that concurrent compilation reports finish in the same order.
Keep the ordinary four senders, checked bytes and replacement rule.
No new throughput or latency comparison from instrumented code.

## Decision before the Watch-only trial

Stock compiled Watch again but left WriteSide.Try at its initial
tier. Isolate the watcher from [the earlier two-method change](../early_tier/).
Ask for early optimization there alone. Check all method bodies,
hold a handler and keep the eight warmed probes on the worst socket
setting. Expect one FullOpts entry and no Watch OSR recompilation
within the diagnostic windows. This may lose profile feedback.
Use the unchanged short four-process CPU comparison only after those
controls. Keep stock, early, early, stock. Require the costlier
candidate to beat the cheaper stock by at least 10% and more than
the stock spread, separately for first, later and lifetime CPU
including startup and both warmups. Any stall rejects the candidate.
