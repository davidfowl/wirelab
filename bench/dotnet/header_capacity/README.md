[.NET server benchmarks](..) / [#196](https://github.com/davidfowl/wirelab/issues/196)

# What does growing the request header list cost?

The public handler can keep a request after the connection closes. The
[private build](run.py) preserves its owned list, strings and field order.
Only the initial capacity changes.

After reading the request line, look for the end of a complete field section
in the unread span (at most 8 KiB). Count the lines up to that point and cap
the estimate at the field limit. An empty section or an incomplete section
uses normal list growth. This hint never reads the stream or advances the
cursor. The existing reader still validates each line.

A Host-only request normally allocates four slots. Saving three 16-byte
entries explains 48 bytes on this x64 runtime. With 51 fields, growth
allocates arrays of 4, 8, 16, 32 and 64 entries. A single 51-entry array
saves 73 slots and four 24-byte array headers, or 1,264 bytes.

## Measurements

| Request | Stock B/op | Hint B/op | CPU | Elapsed | Slower on both |
|---|---:|---:|---:|---:|---:|
| Host only | 672 | 624 | −27.8% | −27.8% | 2/8 |
| 51 fields | 6,288 | 5,024 | −4.5% | −4.5% | 3/8 |
| Host and one 4 KiB value | 8,920 | 8,888 | +13.5% | +13.5% | 5/8 |
| Host only, one-byte reads | 672 | 672 | −8.7% | −8.7% | 3/8 |

Both BenchmarkDotNet pairs and all eight process pairs agree on the
allocation differences. Median process peaks were 70.20 and 70.19 MiB.
Timing is less conclusive. Both BenchmarkDotNet pairs were slower for
wide values (4.134 to 5.129 and 3.879 to 4.666 µs/request). The extra scan
touches a long value twice to save just 32 bytes. Even the split control,
with identical allocations, varied substantially.

**Keep this candidate private.** No case triggered the repeated slowdown
threshold. The wide-value cost still warrants a comparison with a constant
time check for a blank line immediately after the first field. No general
CPU improvement is established.

## Scope and reproduction

[One driver](results/builds.json) loads either library. The
[checks](Check.cs.in) cover 1, 2, 4, 5, 51 and 100 fields, repeated names,
a different pipelined successor and whole or single-byte reads. Buffered
and streaming handlers verify the lists before and after yielding. The
driver checks both saved lists again after connection disposal. Each build
passed 24 connections and 48 replies.

The [timed exchange](../../csharp/Exchange.cs) uses inline in-memory I/O,
64 requests per connection and a three-byte response. Each of eight
[process pairs](results/CPU.jsonl) alternates launch order, disables tiering
and measures 16,384 requests per case after 4,096 warmups. The table uses
median paired changes. Keep the existing investigation threshold of over
5% on both medians and slower on both in at least seven pairs.

BenchmarkDotNet 0.16.0-preview.2 ran in process with default tiering,
three warmups and five 150 ms target iterations per case. The raw reports
retain all iterations in launch order
[stock](results/1-stock.json), [span](results/2-span.json),
[span](results/3-span.json), [stock](results/4-stock.json).
The host was shared. Socket throughput, tail latency and suspended reads
need separate measurements.

Run from the repository root with .NET SDK 11.0.101 and runtime 11.0.1.
Pick an available CPU for the timed command. Each capture needs a new directory.

```sh
source env.sh
python -m bench.dotnet.header_capacity.run --report
python -m bench.dotnet.header_capacity.run --check
DOTNET_PROCESSOR_COUNT=2 taskset -c 3 python -m bench.dotnet.header_capacity.run /tmp/http11-header-run
```
