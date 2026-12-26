# Cost of reserving a generated chunk's CRLF

At [b140593](https://github.com/davidfowl/wirelab/commit/b140593d3bafbd495befc52c7cebc134c9e50ee5)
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

## Server checks on the same writer

The six Release builds succeeded with existing nullable annotation warnings.
The checks below used the writer in b140593. The selected conformance
run passed 374 ordinary, 3,486 server handoff and 48 request body schedules.
The standalone modes, duplex run and 32 late-completion controls passed.
The deadline check also rejected its mutation.

```sh
source env.sh
for p in src/csharp tests/library/csharp examples/csharp examples/client/csharp comparison/boundary/csharp verification/inspect
do
    dotnet build -c Release "$p" || exit 1
done
python conformance/suite.py conformance/project.json --servers-only ".NET 11"
for mode in response-writer async-response producer-close write-lifetime stream-schedule exchange-schedule schedule simulation body-lifetime early-hints server-handoff-lifetime
do
    dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll "$mode" || exit 1
done
dotnet run --project tests/server/duplex -c Release
python -u evidence/check-response-deadline.py
python -u -m tests.library.idle_slots csharp
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll metrics
```

The last two commands had variable results. The single-CPU metrics failures
also occurred on the parent. See [#193](https://github.com/davidfowl/wirelab/issues/193)
for exact schedules and two-CPU controls. The idle check uses a text reply
via Generate, outside the changed streaming Fill path. The table retains
every busy-client EOF on this candidate, including the multi-server run
which failed in its .NET phase. Durations are client observations in ms.
They do not tell when the server received bytes or started its idle budget.

| Client | Follow-up | Reply to send | Between sends | Send to failure |
|---:|---:|---:|---:|---:|
| 44 | 18 | 99.75 | 132.42 | 30.18 |
| 29 | 12 | 355.44 | 362.94 | 4.71 |
| 68 | 9 | 34.89 | 118.74 | 7.01 |
| 8 | 27 | 234.95 | 237.09 | 0.04 |

One standalone repeat passed. Two parent runs passed. A further interleaved
parent, candidate, candidate, parent sequence passed except for client 8
in the first candidate run. This small sample leaves the [#4](https://github.com/davidfowl/wirelab/issues/4)
progress question open. No timeout or success criterion changed. These
checks do not clear the full cross-language or release gates.

### Can a wrong operation count halve the reported time?

The pinned in-process job uses the same operation count for all five
actual measurements and the memory sample of one case. Each operation
is one request. At 0a541ae doubling all five counts for a case still
passed divisibility by 16 and halved its median without changing any
clock sample. Check each denominator against the memory record and
the reported allocation against the separate allocated-memory metric.
These are consistency checks within one export. Changing matching
fields together can still pass.

### Does the result repeat on the integrated writer?

At [0a541ae](https://github.com/davidfowl/wirelab/commit/0a541ae), a
second [32-process capture](integration/process.jsonl) and four new
BenchmarkDotNet launches ran on CPU 2 alongside compilation and server
checks. Replay with `python bench/dotnet/chunk_reserve/report.py bench/dotnet/chunk_reserve/integration`.

| Payload B | Same CPU | Same elapsed | Aligned CPU | Aligned elapsed | Both slower |
|---:|---:|---:|---:|---:|---:|
| 3 | −4.1% | +8.7% | +3.8% | −3.6% | 4/8 |
| 1,024 | −4.4% | −15.6% | +13.6% | +7.5% | 4/8 |
| 65,528 | −15.0% | −14.4% | −3.2% | −31.7% | 1/8 |
| 65,529 | +28.6% | +16.8% | −39.7% | −39.2% | 0/8 |
| 65,530 | −8.3% | −16.5% | −25.1% | −45.1% | 1/8 |
| 65,531 | −4.7% | −5.2% | −12.4% | −26.1% | 2/8 |

The paired CPU and elapsed medians rose again at 1 KiB. Four pairs
slowed on both clocks, below the unchanged seven-pair criterion.
The same-build pair at 65,529 varied by +28.6% CPU. At that payload,
BenchmarkDotNet reported 8.576 and 8.312 µs/request for stock and
5.078 and 5.790 for aligned. All 24 cells again reported 696 B/request.
Only the held-write observations isolate the avoided pool rental.
The measurements do not establish a general throughput improvement.

Reviewer `review139` independently recomputed all 24 paired medians
and six counts from [7be988f](https://github.com/davidfowl/wirelab/commit/7be988f)
and reproduced the controls and 17 unit tests. All 3,908 selected .NET
server cases passed. The wider idle check lost client 78's follow-up 8
after 31.23 ms from reply verification to send, 206.84 ms between
attempts and 1.10 ms to EOF. The isolated repeat completed all 128
clients with a longest pause of 129.96 ms. Neither measurement dates
the worker's decision.
