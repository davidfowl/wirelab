# Should the transport loops optimize on their first call?

## Plan before measurement

The [watch transfer comparison](../watch_ledger/) found large swings
in tiered JIT CPU. Instead of changing where a ready side runs, test
compiling just the two loops that retrieve and dispatch socket events
and send a reply suffix. Keep the shipping .NET 11 settings, including
default tiering, and request AggressiveOptimization only for
SocketWatch.Watch and WatchedStream.WriteSide.Try. A cost paid before
measurement still counts. Early optimization may also lose dynamic
profile feedback.

Test the emitted methods and their actual tiers separately from
measurement. Keep the eight independent probes and two-second hold
on blocking callbacks. In counter-free stores run two opposed
orders of stock and changed library with four senders, 64 KiB
and checked bodies. Record process CPU before the first window,
then early and later windows, client clocks and scheduling,
PSS and p99. Use the [existing CPU rule](../../scale/kestrel/dated/report.py)
of at least 10% and more than the stock spread in each window.
Reject a stall regardless of CPU. The short probe can reject an
idea but cannot establish a production speedup.

Use stock, early, early, stock with a fresh server per launch. Each
server does both short [windows](run.py). The first driver warms
with 1,024 requests and measures 4,096. The second starts new
connections, warms with 8,192 and measures another 4,096. Keep
process lifetime CPU at both boundaries, including startup, setup,
warmup and driver close. Apply the same CPU rule to lifetime CPU
after both windows as well. These are later samples under default
tiering. They need not represent a fully optimized server.
