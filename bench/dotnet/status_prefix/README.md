[.NET measurements](..) / [#206](https://github.com/davidfowl/wirelab/issues/206)

# Is it worth formatting 200 every time?

**Keep the current writer.** A single literal saved no managed bytes in
memory and the small-response CPU medians rose on loopback. Timing varied
even between identical binaries. [#5](https://github.com/davidfowl/wirelab/issues/5)
remains open.

The [.NET writer](../../../src/csharp/ResponseBuffer.cs) already treats
200 specially. It appends the protocol, formats the three digits into
the pooled buffer, then appends the reason and the Date field name.
The [experiment](run.py) replaces those operations for 200 with one
literal in a temporary library.

```csharp
Append("HTTP/1.1 200 OK\r\nDate: "u8);
```

The [Kestrel writer](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1OutputProducer.cs#L353-L359)
writes the protocol separately and [reuses status bytes](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/ReasonPhrases.cs#L89-L108).
Its [formatting and cache tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/ReasonPhrasesTests.cs#L12-L40)
prompted the experiment. We read these tests. Both timed builds run WireLab.

## Which bytes must stay the same?

[RFC 9112 §4](https://www.rfc-editor.org/rfc/rfc9112#section-4) requires a
space after the status even when the reason phrase is absent. WireLab
uses `OK` only for 200. The first byte after the second space matters.

```text
HTTP/1.1 200 OK\r\nDate: …
HTTP/1.1 201 \r\nDate: …
```

The [public API check](Check.cs.in) pairs each status from 200 to 599
with a 200 on a single stream, in both orders. Each build must deliver
1,600 exact status lines, parseable 29-byte dates, the right length
fields for empty responses and a close on the second reply. This checks
serialization given a handler's choice. It does not establish when that
status is appropriate for an application.

The [Date experiment](../date/) exposed an outdated assumption in
this check. Since [#136](../../../spec/HANDOFF.md#what-does-a-426-say),
a listener without an upgrade protocol converts a handler's 426 to
500. We now configure `example/1` and require a 426 with both Upgrade
and Connection fields. The second response also has to signal close.
The original measurements below used 200 and are unchanged.

### Can the check identify a mistake?

The first check threw from `WriteAsync` when we changed `OK` to `Ok`.
The server handled the exception as a transport failure and the test
reported an incomplete pipeline. It could also count a final write before
checking its bytes. The revised check collects the two empty responses
outside the timed workload and inspects them after the server returns,
independently of write boundaries. Both libraries passed again. The
`--check` command rebuilds two altered candidates. It requires the wrong
phrase to fail at 200 and a missing space after the status to fail at 201.

The [compiled writer proof](../../../verification/error_writer#what-about-200-ok)
covers the shipped helper. Running its metadata reader on the temporary
candidate stopped before Lean. The reader expected a literal at byte
offset 1 of `Start`. The candidate loads the constant 200 there for a
branch. The decoder and proof would need updating before adoption.
A wire test cannot supply that missing connection.

## What did the CPU samples show?

The [timed revision](https://github.com/davidfowl/wirelab/tree/ed1ef59/bench/dotnet/status_prefix)
predates the diagnostic change above. The timed handlers and server
sources stayed unchanged. [One driver and two libraries](results/builds.json) used .NET SDK
11.0.101, runtime 11.0.1 and `DOTNET_PROCESSOR_COUNT=2`
on a shared AMD EPYC 9V74 host. In the saved results `span` means the
literal. The [process pairs](results/CPU.jsonl) alternated order with
tiering off and measured 16,384 requests after 4,096 warmups per case.
CPU and wall changes are medians of eight paired differences relative to
stock. Positive values mean the literal took longer.

| Request | B/GET in both builds¹ | CPU | Wall | Both higher |
|---|---:|---:|---:|---:|
| Host only | 672 | +18.8% | +18.8% | 5/8 |
| 51 fields | 6,288 | −12.7% | −12.7% | 3/8 |
| One extra 4 KiB value | 8,920 | +39.2% | +39.1% | 5/8 |
| One-byte reads | 672 | +10.4% | +10.5% | 5/8 |

¹ Managed bytes per operation from BenchmarkDotNet 0.16.0-preview.2.
The four default-tiering launches ran in process with three warmups and
five 150 ms target iterations each. For Host only, the raw median went
from [1.844](results/1-stock.json) to [1.512](results/2-span.json) µs.
With order reversed the literal took [1.538](results/3-span.json) and
stock took [1.414](results/4-stock.json) µs. Peak process memory in the
separate CPU runs had medians of 70.16 and 70.21 MiB for stock and literal.

## On loopback

The [paired driver](../../paired) checks every reply. Each process warmed
up on 2,048 GETs and measured 4,096 more with server GC and tiering off.
[Identical builds](results/aa.csv) ran first. The [comparison](results/ab.csv)
changed [only Http11.dll](results/sockets.json). Together they measured
524,288 requests across 128 fresh server processes.

| Clients | Body | CPU | Wall | p99 | Both clocks higher | p99 higher | Identical builds p99 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 3 B | +18.86% | +9.11% | +13.23% | 4/8 | 4/8 | +48.48% |
| 1 | 64 KiB | +9.50% | +9.31% | +37.68% | 5/8 | 6/8 | +62.69% |
| 4 | 3 B | +16.77% | +15.61% | +6.04% | 5/8 | 4/8 | +10.79% |
| 4 | 64 KiB | −0.11% | +8.61% | +24.40% | 4/8 | 4/8 | +26.41% |

Each percentage is a median of within-pair changes. The last column
compares two launches of stock. Under the [existing criteria](../header_capacity/single/sockets.py)
a median increase above 5% needs seven of eight pairs higher on both
clocks or seven higher on p99 for the corresponding flag. No row crossed
either threshold. The controls show why this is weak evidence for parity.

For three-byte replies, median throughput went from 4,953 to 4,103 GETs/s
at one client and 8,913 to 8,584 at four. Median process peak RSS across
these four groups ranged from 53.94 to 54.11 MiB. Throughput uses each
process's measured count divided by its wall time before taking medians.
Client scheduling contributes to wall time and latency. Both timed sizes
return 200 and still format Content-Length. We did not time mixed statuses,
isolate the cost of a single formatter call or reproduce the original
writer comparison.

## Reproduce

Use a new output directory on Linux. The first command after setup replays
the saved measurements without starting a server.

```bash
source env.sh
export DOTNET_PROCESSOR_COUNT=2
python -B -m bench.dotnet.status_prefix.run --report
python -B -m bench.dotnet.status_prefix.run --check
python -B -m bench.dotnet.status_prefix.run "$(mktemp -d)/results"
python -B evidence/check-error-writer.py
```
