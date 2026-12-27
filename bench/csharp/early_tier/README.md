# Should the transport loops optimize on their first call?

**Leave the two methods at the runtime default.** Asking the JIT for
full optimization immediately lowered first-window and lifetime CPU
within both pairs. The later result changed direction. All three
comparisons missed the existing separation rule. No shipping change.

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

## Why these two methods?

Pinned Kestrel marks the long-running [receive](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/Internal/SocketConnection.cs#L134-L156)
and [send](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/Internal/SocketConnection.cs#L269-L292)
loops with AggressiveOptimization. Its [LargeDownload test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/FunctionalTests/ResponseTests.cs#L43-L94)
writes a 1 KiB pattern 1,024 times and reads the complete response.
That test makes no tier or CPU assertion. Source and test review only.

Try the same hint on WireLab's [shared event loop](https://github.com/davidfowl/wirelab/blob/2164d6013c05ae68da8fdc894a9d5766e6bee9d7/src/csharp/SocketWatch.cs#L180-L229)
and [write retry loop](https://github.com/davidfowl/wirelab/blob/2164d6013c05ae68da8fdc894a9d5766e6bee9d7/src/csharp/SocketWatch.cs#L443-L482).
The watch may run for many batches. The writer can return after one
send. Neither is Kestrel's asynchronous pipe loop. The [Go driver](../../scale/main.go)
checks the status, length, lack of transfer coding and body on each
GET. It checks repeated 64 KiB replies, with one outstanding request
on each socket. Identical bytes every 256 positions can hide a shift.
The [existing owner, pause and takeover rules](../../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection)
stay intact. Compilation can still affect elapsed-time decisions.
This intervention is specific to .NET JIT. There is no corresponding
tier switch in the native Rattle or Blood builds.

## Did the runtime honor the request?

[The build](build.py) changes two method attributes on 2164d601.
[Inspect](Inspect.cs.in) compares metadata-order names, signatures,
attributes and bytes for all 903 nonempty method bodies, allowing
only the two implementation flags to change. [The check](inspect.txt)
also rejected stock versus itself with exit 42. This does not compare
every metadata table, debug data or inlined machine code.

[Separate probes](control.jsonl) used these same libraries in a
dispatch fixture, with JIT listing enabled and the single socket
thread setting. Only the method headings were saved.

| First observed entry | Stock | Early |
|---|---|---|
| SocketWatch.Watch | Instrumented Tier0 | FullOpts |
| WriteSide.Try | Instrumented Tier0 | FullOpts |
| ReadSide.Try | Tier0 | Tier0 |

All eight independent sockets completed in each two-second blocked
handler check. Codex root independently rebuilt 03577504 and matched
the 903 body comparisons and the rejected unchanged control. At
5e687397 both sets of first listings matched and 8/8 probes completed
in each case. The independent DLL hashes differed. This checks the
diagnostic build path. It does not establish which code version
executed each measured request or the effects of later profile-guided
optimization.

## What happened in the four clean launches?

[All trials](trials.jsonl) used the original store host and default
runtime options. No JIT diagnostics or handoff counters ran in these
servers. Setup CPU includes startup, readiness and storing the body.
Lifetime is the process CPU through the end of the second driver,
divided by 17,408 GETs, including warmup.

| Order | Library | Setup ms CPU | First µs/GET | Later µs/GET | Lifetime µs/GET | First → later p99 ms | First → later GET/s |
|---|---|---:|---:|---:|---:|---:|---:|
| 1 | Stock | 217.38 | 558.74 | 97.52 | 361.98 | 27.33 → 12.44 | 1,581 → 5,007 |
| 2 | Early | 387.14 | 254.53 | 432.68 | 347.29 | 24.59 → 31.72 | 2,276 → 1,787 |
| 3 | Early | 269.88 | 178.84 | 166.53 | 216.00 | 13.20 → 9.55 | 4,325 → 5,199 |
| 4 | Stock | 422.18 | 229.10 | 214.88 | 243.96 | 12.14 → 17.10 | 3,518 → 3,291 |

| Order | Tiered JIT CPU µs/GET | Client CPU µs/GET | Client runnable wait µs/GET | Server PSS peak KiB |
|---|---:|---:|---:|---:|
| 1 | 175.08 → 19.08 | 203.80 → 49.46 | 706.69 → 253.75 | 27,675 → 33,498 |
| 2 | 49.21 → 211.15 | 117.21 → 120.56 | 417.73 → 538.98 | 27,346 → 33,435 |
| 3 | 44.81 → 56.84 | 81.49 → 71.47 | 261.88 → 284.02 | 27,536 → 25,021 |
| 4 | 40.84 → 69.96 | 109.78 → 107.11 | 263.37 → 346.05 | 23,077 → 26,059 |

Pairing 1 with 2 and 4 with 3 yields first-window CPU changes of
−54.45% and −21.94%. Lifetime changes are −4.06% and −11.46%.
Later CPU rose 343.70% in one pair and fell 22.50% in the other.
The [Lean predicate](../../scale/kestrel/fields/replies/Separation.lean)
requires the costlier early copy to beat the cheaper stock copy
by at least 10% and more than the stock spread. First-window stock
alone differed by 329.64 µs per GET. A win there was impossible
with that spread. Keep both starts and the failed comparison.

[Process clocks](../../scale/copy_path/run.py) include client sorting.
Driver throughput excludes sorting and includes redials. Latency
excludes replacement dialing. Linux runnable wait sums matched client
threads and can exceed wall time. PSS is sampled about every 25 ms
and at each boundary. It can miss peaks and does not measure allocations.

The named tiered JIT thread can work on many other methods, while
other threads can also compile code. Each window lost two thread
identities. The server CPU left after matched task charges ranged
from 40.29 to 239.45 µs per GET, including scan skew. The JIT column
is a partial observation, with no strict lower bound on compilation
inside the process clock window. Subtracting it would not isolate
the two loops. [Earlier counters](../watch_ledger/) found 4,755 pool
submissions during 10,000 GETs on the original policy at 64 KiB.
These uninstrumented launches cannot tell us whether that rate held.

The middle pair shares a time interval on a busy machine. The later
samples still include tiered work. A quieter scheduled comparison
should wait for compilation activity to settle before checking the
tradeoff with profile feedback. No new deployment or release claim.

## Reproduce

Linux x64, .NET SDK 11.0.101 Release with server GC and default
tiering, Go 1.27.5, Lean 4.19.0. This host denied namespace creation.
We used exclusive loopback under the shared timing lock on CPUs 0
and 1. The store runs also held the port 18125 lock. Codex root
independently replayed 8d3c1495 with all eight tests and the three
Lean decisions. No independent timing run.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
m=bench.csharp.early_tier
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
d=$(mktemp -d)
python -B -m "$m.build" "$d/app"
python -B -m "$m.inspect" "$d/app"
python -B -m bench.scale.copy_path.build "$d/driver"
python tools/netns.py taskset -c 0,1 python -B -m "$m.control" "$d/app" > "$d/control.jsonl"
python tools/netns.py taskset -c 0,1 python -B -m "$m.run" "$d/app" "$d/driver/client" > "$d/trials.jsonl"
python -B -m "$m.report" "$d"
```
