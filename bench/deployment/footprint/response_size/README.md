# Can we shrink the C# response record?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Private layout change](compact.patch) ·
[Factory benchmarks](bench/)

**Eight bytes saved per response, no consistent reduction in resident
memory.** [BenchmarkDotNet](bench/samples.csv) measured 72 → 64 bytes
for a response over memory, a synchronous writer or a fixed stream.
A text response with its default header went from 192 to 184 bytes.
The [Native AOT tests](#did-the-server-benefit) missed both CPU and
both memory targets. The shipping library is unchanged.

The [store handler](../../../../comparison/boundary/csharp/Program.cs#L52-L77)
returns a new response over existing bytes for every successful GET.
Even that response carries a tag for the type of writer and a nullable
length for generated bodies. Neither field requires a separate allocation.
Removing the tag and shortening the length field together could shrink
the record by one alignment unit.

## Did the server benefit?

[All six launch orders](trials.jsonl) used the ordinary Native AOT
store, the compact build (`scratch`) and a second process started from
the same stock executable (`repeat`). Each served 1,000 persistent
connections with 1,024 available slots. Every peer made a warmup GET,
96 paced GETs and one final reuse GET. The body was 1 KiB.

| Median of six launches | Stock | Compact | Repeat |
| --- | ---: | ---: | ---: |
| PSS with peers open, MiB | 15.79 | 15.80 | 16.45 |
| PSS after drain, MiB | 15.96 | 15.87 | 16.46 |
| Server CPU per paced GET, µs | 12.59 | 13.90 | 14.16 |
| Server CPU including setup per GET, µs | 13.96 | 15.29 | 16.06 |
| Client CPU per paced GET, µs | 17.51 | 20.41 | 18.97 |
| Paced GET/s | 20,147 | 20,138 | 20,126.5 |
| Dispatch p99, ms | 44.16 | 26.61 | 33.67 |
| Exchange p99, ms | 31.31 | 22.42 | 27.24 |
| Scheduled p99, ms | 99.19 | 89.67 | 96.96 |

The [original decision](../conserve/Gates.lean) compares the candidate
with the mean of its controls **within each round**. Median paired server
CPU must stay flat or fall. It rose 2.50% during the paced interval and
2.19% including setup. Stock versus stock differed by up to 19.56% on
paced CPU. This run cannot establish the true size or direction of the
CPU effect.

PSS counts the process share of resident pages. It must fall below both
controls in every round. The median paired change was −6.46% with peers
open and −6.03% after drain. In both cases only four rounds passed. In
round one compact used 19.35 MiB with peers open versus 15.23 and
15.32 MiB. It also exceeded both controls in round five.

The client schedules 1,000 requests every 50 ms. Scheduled latency
includes late dispatch. Exchange latency starts at the client write.
The p99s need not belong to the same request. The [send timing study](../residency/reply/)
explains why these clocks cannot tell us when the server recorded the
return of its send. This run has no per-send marks. The throughput is
paced and the p99s do not establish a speedup.

The median scheduled p99 looks lower in the table. Pair the launches
within each round and the result reverses. Scheduled p99 rose in four
rounds, with a median change of **+24.44%** across the six. Changes
ranged from −87.24% to +145.82%. Client CPU rose 5.43% on the same
paired comparison. The independent reviewer `admission_gap_reviewer`
found this reversal while recounting the [archived data at 12252438](https://github.com/davidfowl/wirelab/tree/12252438/bench/deployment/footprint/response_size).
They reproduced the request totals and all four decisions without
rerunning the load.

The 576 ordinary waves per build included 25 late waves on stock,
28 on compact and 28 on repeat. Of compact's 28 misses, 19 took at
most 50 ms from release to completion. A late release consumed the
rest of the budget.

Four separate diagnostic launches reversed order. Stock allocated
409.65 and 409.13 B per paced GET versus 401.72 and 402.35 for compact.
These are whole-process deltas. With 1,000 peers still open after
forced collection, stock held 3.020 and 3.010 MiB of managed data and
compact held 3.039 and 3.026 MiB. Most responses are short lived.

Across 22 launches all 2,156,000 GETs passed validation, including
warmup and final reuse. There were no throttled periods in the recorded
windows. Lean agreed with all 2,112 wave decisions and both pairs of
CPU and memory decisions. Replay the [archive](trials.jsonl) with
`python -B -m bench.deployment.footprint.response_size.report`.

## What must still work?

| Body source | Length after a copy with a different `Body` |
| --- | --- |
| Memory | Length of the replacement |
| Text | UTF-8 byte count of the original text |
| Synchronous writer or fixed stream | Declared length, including zero |
| Open stream, duplex, early hint or handoff | Unknown |

The experiment reserves −1 for unknown. Public writers reject negative
lengths. The source object selects the writer, so changing `Body` on a
copy cannot make a producer into a memory response. Callers can keep
either record. Both must share the same headers and trailers even if
neither list existed when the copy was requested.

Kestrel [resets response headers and existing trailers](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpProtocol.cs#L404-L412)
between requests. Its [header storage](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpHeaders.cs#L22-L42)
has an inline nullable length. Its [tests for clearing that value](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/HttpResponseHeadersTests.cs#L377-L399)
expect null. That distinction prompted the unknown versus zero control
here. Reusing a WireLab public record would require changing who can
keep it. We read the Kestrel sources and tests without executing them.

## Which checks passed?

The [consumer](checks/Program.cs) compiled once against the stock API
and passed on both measured DLLs. A control that encoded unknown as
zero failed on the open stream. The [20 existing consumer groups](../idle/session/check.py)
and parked and concurrent progress checks passed on both libraries.
The four-slot control timed out as expected. Each ordinary native store
passed 535 EOF cases and 45 field and reuse GETs. These are selected
checks. They do not prove all callback or connection schedules.

The [body lifetime check](../../../../tests/library/csharp/BodyLifetime.cs#L42-L80)
sends two POSTs at a time, retains the first request body and checks
both 204 responses. [Current-thread allocation](checks/body.csv) fell
by exactly eight bytes per request in 15 of 18 cases. For a 131,073-byte
chunked POST it fell by 958 bytes. At 524,307 bytes it **rose** by 874
bytes for fixed length and 193 for chunked. These last three samples
each cover eight requests, include the request path and cannot isolate
the source of the difference.

## Reproduce

From the repository root on Linux x64, use SDK 11.0.101, runtime
11.0.1, Go 1.27.5 and Lean 4.19.0. The [build](build.sh) exports
[1ff991c5](https://github.com/davidfowl/wirelab/tree/1ff991c5/src/csharp)
twice and changes only the second copy. Both use runtime async and
server GC. The build compares the Release library with the input to
the ordinary Native AOT compiler and checks the diagnostic library
bytes too. Use an empty work directory and leave GC overrides unset.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=4
umask 077
ulimit -c 0
work=$(mktemp -d)
d=bench/deployment/footprint/response_size
n=bench.deployment.footprint.first_fill.writer.reconnect.frames.scratch.native
bash "$d/build.sh" "$work/pair"
taskset -c 0-3 python -B -m "$n.run" "$work/pair"
python -B -m "$n.report" "$work/pair"
bash "$d/checks/run.sh" "$work/pair"
python -B -m bench.deployment.footprint.idle.session.check "$work/pair"
python -B -m "$n.check" "$work/pair"
```

Reserve CPU 4 for the paced client and keep other benchmarks and builds
out of the timed interval. Use `python tools/netns.py` for listeners
where supported. Namespace creation was denied here, so we used the
repository's port lock on loopback. Run the [factory benchmark](bench/)
separately. Its JIT measurements cover construction only.
