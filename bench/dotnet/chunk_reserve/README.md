# Cost of reserving a generated chunk's CRLF

At [ae7e0a9](https://github.com/davidfowl/http11/commit/ae7e0a9c9a7494a5781ff7d3a6614e1c80e1bdcd)
the .NET writer reserves both final bytes before invoking the generator.
RFC 9112 §7.1 requires the delimiter. Reservation order is a local choice.
The [held-write probe](../../csharp/held_chunks) explains why only two
payload sizes here save a second large rental and copy. The suspended
buffer size stays the same.

## Replay or measure

Run from the repository root. Replay only needs Python 3.11 or newer.
Live runs need the pinned .NET SDK and one available Linux CPU for timing.

```sh
d=bench/dotnet/chunk_reserve
python "$d/report.py"
python -m unittest bench.dotnet.chunk_reserve.test_report
source env.sh
python "$d/capture.py" --check
out=$(mktemp -d)/results
taskset -c 2 python -u "$d/capture.py" "$out"
python "$d/report.py" "$out"
```

[One driver](Program.cs.in) serves 16 sequential GETs per invocation
over an in-memory stream. The handler creates a streaming reply, fills
one generated chunk and ends the message. Setup checks the cleared span,
framing, payload, connection policy and terminal bytes for every reply.
Timed calls check synchronous completion and read, fill and write counts.
There is no network, queue, suspended flush or independent client clock.

[Capture](capture.py) builds the production library (aligned) and privately
reconstructs the prior writer (stock). It uses byte-identical driver DLLs
and distinct library DLLs, sets DOTNET_PROCESSOR_COUNT=2 and pins the
process tree to one logical CPU. [Build hashes](results/builds.json)
identify the captured pair. Replay checks internal consistency and cannot
authenticate the files or prove which binary ran.

## Process CPU and elapsed time

[32 fresh processes](results/process.jsonl) used tiering off. Each of
eight blocks includes stock twice as a same-build control, then stock
and aligned, varying both pair order and the order within each pair as
in [#183](../absolute/control). Sizes run in table order. The first two
use 8,192 warmup and 32,768 measured requests each, the rest 2,048 and
8,192. Process CPU and elapsed counters are in 100 ns ticks. Percentages
are medians of paired changes. Positive means slower. The last column
counts pairs where aligned took longer by both clocks.

| Payload B | Same CPU | Same elapsed | Aligned CPU | Aligned elapsed | Both slower |
|---:|---:|---:|---:|---:|---:|
| 3 | −10.3% | −20.8% | −9.8% | −11.6% | 3/8 |
| 1,024 | −6.4% | −5.4% | +3.6% | +8.3% | 5/8 |
| 65,528 | +5.6% | +5.8% | −5.8% | +26.5% | 3/8 |
| 65,529 | +1.5% | −8.4% | −41.6% | −44.5% | 0/8 |
| 65,530 | +1.3% | +2.2% | −21.6% | −15.4% | 1/8 |
| 65,531 | +5.5% | +30.6% | −9.4% | +5.3% | 3/8 |

No row met the #183 investigation rule of at least seven pairs slower on
both clocks and both medians above +5%. This does not establish equivalence.
The host also ran builds and verification. Even identical binaries differed
by 30.6% in median paired elapsed time at 65,531. The two middle sizes
showed lower measured CPU, while 1,024 regressed on both medians.
Thread allocations stayed at 695.5 B/request. Median lifetime peak working
sets were 70.14 MiB stock and 70.12 MiB aligned, including all earlier
sizes and runtime startup.

## BenchmarkDotNet

With tiering enabled, each in-process launch used three warmups and five
150 ms target iterations. These are medians of all five raw Workload
Actual rows in µs/request. OperationsPerInvoke already accounts for the
16 requests. BenchmarkDotNet reported 696 B/request in every cell.
These elapsed times include scheduling delays. Process CPU was measured
separately above.

| Payload B | [Stock](results/1-stock.json) | [Aligned](results/2-aligned.json) | [Aligned](results/3-aligned.json) | [Stock](results/4-stock.json) |
|---:|---:|---:|---:|---:|
| 3 | 5.153 | 3.063 | 4.474 | 3.797 |
| 1,024 | 7.602 | 2.920 | 3.744 | 2.985 |
| 65,528 | 7.175 | 7.242 | 7.772 | 13.329 |
| 65,529 | 10.759 | 8.194 | 11.064 | 11.854 |
| 65,530 | 19.769 | 14.716 | 9.293 | 15.311 |
| 65,531 | 18.245 | 15.387 | 7.639 | 4.817 |

The narrow result is reduced rental traffic in the two boundary cases.
These data do not establish a general throughput, memory or latency win.
