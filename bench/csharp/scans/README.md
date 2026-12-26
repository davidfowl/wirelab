[.NET 11 measurements](../README.md) / Field and URI scans

# Where do span searches help?

A 4 KiB field **name** costs CPU in token validation. A 4 KiB incoming field **value** takes a different path. The server preserves its Latin-1 bytes, including obs-text, and the reader already searches for line boundaries. Optimizing the first case tells us very little about the second.

The [request parser](../../../src/csharp/Server.cs) checks an exact ASCII Host match and uses a cached token alphabet for other names. It checks the target for non-visible bytes and fragments before converting it to text. The [target parser](../../../src/csharp/Target.cs) skips ordinary characters and checks each percent escape separately. The [writer](../../../src/csharp/Application.cs) permits HTAB, space and visible ASCII in outgoing values. Applying its alphabet to incoming values would change the protocol.

## Ten alternating pairs

Each cell is median **process CPU in µs per request**, including the public handler and validating stream. Wins count pairs in which the changed build used less CPU. Each build handled 32,768 timed requests per workload per pair after 2,048 warmups. [Raw counters](inline.csv) include wall time and managed allocation.

| Workload | Before | After | Wins | Managed bytes/request before → after |
| --- | ---: | ---: | ---: | ---: |
| Short GET with two Link fields | 3.688 | 3.586 | 4/10 | 671.88 unchanged |
| 4 KiB incoming value | 5.848 | 6.030 | 5/10 | 8,919.88 unchanged |
| 50 short fields | 16.663 | 16.497 | 7/10 | 6,287.88 unchanged |
| One byte per read | 5.508 | 5.517 | 4/10 | 671.88 unchanged |
| 4 KiB incoming name | 13.203 | 6.202 | 10/10 | 8,927.88 unchanged |
| 4 KiB target | 21.583 | 7.327 | 9/10 | 8,831.88 unchanged |
| 128 percent escapes | 6.112 | 4.862 | 8/10 | 2,431.88 unchanged |
| Absolute URI with query | 3.513 | 2.729 | 8/10 | 919.88 → 887.88 |
| 4 KiB outgoing value | 6.929 | 3.225 | 10/10 | 671.88 unchanged |

The most repeatable savings were the long name, long target and long outgoing value. The absolute URI no longer creates a two-character array to find the slash or question mark. Allocation is measured after static search sets have been initialized.

**Short requests are inconclusive.** The short GET had a lower median but lost six pairs. The incoming value and one-byte reads had slightly higher medians. In an [earlier eight-pair run](contended.csv) with concurrent compilers the short GET rose from 4.04 to 5.59 µs. This shared host cannot establish parity or a throughput gain across applications. The ten-pair run used the same probe DLL on both sides. The earlier run used the same probe source with separate builds.

## Reproduce

Run from this checkout with .NET SDK 11.0.101. The baseline is a103b53. The intervening merge to fec3aeb changed Blood only. Copy the new driver to a separate directory with the old server DLL so the workloads and assertions match.

```sh
source env.sh
git worktree add --detach ../scan-base a103b53
dotnet build ../scan-base/src/csharp/Http11 -c Release -p:AllowUnsafeBlocks=false
dotnet build bench/csharp -c Release -p:AllowUnsafeBlocks=false
mkdir -p ../scratch/scan-base
cp bench/csharp/bin/Release/net11.0/AllocationProbe.* ../scratch/scan-base/
cp ../scan-base/src/csharp/Http11/bin/Release/net11.0/Http11.dll ../scratch/scan-base/
taskset -c 2 python -m bench.allocations ../scratch/scan-base --scans --rounds 512 --trials 10
```

Linux x86-64, AMD EPYC 9V74, runtime 11.0.1, four-CPU quota. Choose an available logical CPU. The driver disables tiered compilation and reverses the launch order after every pair. It validates the handler inputs, response fields, body, close behavior and I/O counts. Each read and write completes inline, so the thread allocation counter covers the exchange. Divide CPU ticks by ten and by the request count for µs per request.

## Does a slowdown repeat?

For the [confirmation run](repeat.csv), the [rule was set before timing](https://github.com/davidfowl/wirelab/issues/140#issuecomment-8074613517). Each group launched the original, candidate, candidate and original in that order. A group counts as slower if the mean of the two candidate times exceeds the mean of the two original times. The last column counts increases larger than both within-build repeat gaps. Investigate if at least seven of eight groups slow down and at least six exceed both gaps. This screen can miss small changes.

```sh
taskset -c 2 python -m bench.allocations ../scratch/scan-base --scans --rounds 512 --trials 16 > ../scratch/repeat.csv
python bench/csharp/scans/repeat.py ../scratch/repeat.csv
```

The two CPU columns show medians over 16 launches each, in µs per request. The observer was pinned to one logical CPU. Other project work shared the CPU quota.

| Workload | Before | After | Slower groups | Beyond both gaps |
| --- | ---: | ---: | ---: | ---: |
| links | 4.257 | 4.121 | 4 | 1 |
| wide | 5.527 | 7.275 | 7 | 1 |
| many | 15.952 | 17.003 | 3 | 0 |
| split | 5.979 | 5.661 | 2 | 0 |
| long-name | 13.407 | 5.849 | 1 | 0 |
| long-target | 23.438 | 5.864 | 0 | 0 |
| escaped | 5.988 | 4.965 | 2 | 0 |
| absolute | 2.881 | 2.584 | 3 | 0 |
| long-reply | 6.284 | 3.064 | 0 | 0 |

The 4 KiB incoming value cost 32% more at the median. Seven groups were slower, but only one increase exceeded both repeat gaps. The 50-field median also increased, with only three slower groups. Neither crossed both thresholds. The three long scans improved again.

### Repeat with project compilers paused

We repeated the same command, order and thresholds with no other project builds or benchmarks. Linux cgroup CPU throttling counters stayed unchanged during the 110-second [quiet sample](quiet.csv). To recalculate this table, pass `bench/csharp/scans/quiet.csv` to the same analysis script.

| Workload | Before | After | Slower groups | Beyond both gaps |
| --- | ---: | ---: | ---: | ---: |
| links | 3.671 | 3.445 | 4 | 0 |
| wide | 6.416 | 6.062 | 3 | 0 |
| many | 15.841 | 15.569 | 4 | 2 |
| split | 4.706 | 4.584 | 3 | 0 |
| long-name | 13.705 | 6.980 | 0 | 0 |
| long-target | 19.460 | 6.576 | 0 | 0 |
| escaped | 6.219 | 5.542 | 2 | 1 |
| absolute | 3.060 | 2.543 | 3 | 0 |
| long-reply | 6.709 | 3.074 | 0 | 0 |

The incoming-value slowdown did not repeat. A long field name, long target or long outgoing value took less CPU in every group. The short GET split four groups each way. Keep the distinction between a measurable gain for specific long inputs and a much less certain result for typical traffic.

## What happened on a socket?

Four more [loopback pairs](loopback.csv) used the store application, default tiering, 2,048 warmups and 4,096 measured GETs per process. Median server CPU was 593 → 486 µs per request and median peak RSS was 51,686 → 49,380 KiB. Both metrics improved in only two of four pairs. Baseline throughput varied from 161 to 1,203 requests per second while other builds ran. These measurements check the real application path but cannot support a speed or memory claim.

```sh
dotnet build comparison/boundary/csharp -c Release -p:AllowUnsafeBlocks=false
cp comparison/boundary/csharp/bin/Release/net11.0/Store.* ../scratch/scan-base/
taskset -c 2,4 python -m bench.allocations ../scratch/scan-base --socket --rounds 64 --trials 4
```

## What guards behavior?

[SpanChecks](../../../tests/library/csharp/SpanChecks.cs) runs 18,876 server exchanges per build and hardware setting. It checks all byte values around common vector widths against scalar character rules, malformed escapes, absolute URIs, version precedence and non-ASCII application text. The same tests passed on the old and new DLLs with hardware intrinsics both enabled and disabled.

```sh
dotnet build tests/library/csharp -c Release -p:AllowUnsafeBlocks=false
checks=tests/library/csharp/bin/Release/net11.0/Checks.dll
dotnet "$checks" field-names
dotnet "$checks" span-checks
DOTNET_EnableHWIntrinsic=0 dotnet "$checks" span-checks
python evidence/check-buffered-line.py
python evidence/check-request-line.py
```

The compiled reader check compares a borrowed line **before** reading its successor. The request-line check follows both stores of the line local, including the optional empty-line skip. Lean checks the line and separator rules. The runtime's implementations of span searches, the JIT and the full server remain outside those proofs.
