[Request header capacity](..) / [#198](https://github.com/davidfowl/wirelab/issues/198)

# How many fields can we count in two bytes?

**Keep the candidate private.** It saved managed memory in all 48
candidate socket pairs. The first four-client test triggered the p99
investigation threshold on three-byte responses. An independent CPU
assignment still produced large swings. There is no demonstrated speedup.

After parsing the first field, the reader already knows where the next
line begins. If a complete blank line is in the unread span, the handler
needs one slot. Looking at those two bytes avoids the extra scan of long
values in [#196](..). It does no I/O and changes no cursor or byte budget.
The next call to `RequestLine` still validates and consumes the line.

| Unread bytes after the first field | Capacity on first Add | Why |
|---|---:|---|
| `\r\n` followed by any suffix | 1 | Blank line already buffered |
| `X: value\r\n` | 4 | Another field follows |
| Empty or `\r` | 4 | Keep normal .NET 11 growth until the next read |

These capacities are implementation observations. The public guarantee is
an owned, ordered field collection. Both APIs can retain it across a yield,
the next pipelined request and connection disposal. The [eight cuts and
controls](Boundaries.cs.in) inspect actual list capacity and field values.
The [shared checks](../Check.cs.in) exercise 1, 2, 4, 5, 51 and 100 fields on
buffered and streaming handlers with whole and single-byte reads.

See the [Linux receive timestamps](arrival) for how much time the slowest requests spent on the client after the response arrived.

## In memory

The two libraries shared one [driver](results/builds.json). All eight
[process pairs](results/CPU.jsonl) and both BenchmarkDotNet comparisons
measured **48 fewer managed bytes** for the buffered Host-only GET.
Three unused 16-byte slots account for the difference on x64.

| Request | Stock → hint B/GET | Paired CPU | Paired wall | Both higher |
|---|---:|---:|---:|---:|
| Host only | 672 → 624 | −12.5% | −12.5% | 2/8 |
| 51 fields | 6,288 → 6,288 | −13.6% | −14.5% | 3/8 |
| Host and one 4 KiB value | 8,920 → 8,920 | +2.4% | +2.2% | 5/8 |
| One-byte reads | 672 → 672 | −0.3% | −0.2% | 4/8 |

BenchmarkDotNet 0.16.0-preview.2 ran in process with default tiering,
three warmups and five 150 ms target iterations. The four reports in
launch order are [stock](results/1-stock.json), [hint](results/2-span.json),
[hint](results/3-span.json) and [stock](results/4-stock.json).
The separate process measurements disabled tiering, alternated order and
sampled 16,384 requests per case after 4,096 warmups.

## On loopback

The [socket driver](../../../paired) swaps only the library and checks the
response on every request. It uses server GC, disables tiering and measures
4,096 requests per process after 2,048 warmups. Each connection sends
63 Host-only GETs and one closing GET with a second field. With every
blank line already buffered, the predicted saving is 48 × 63/64 = 47.25
bytes per request. A process-wide GC snapshot includes runtime work.

First run eight [identical-build pairs](results/aa.csv) per workload.
Then run eight [stock versus hint pairs](results/ab.csv). Launch order
alternates inside both groups. The [manifest](results/sockets.json)
binds each library to the in-memory experiment and checks the executable,
configuration and dependency file across all arms.

| Clients | Body | Saved B/GET | CPU | Wall | p99 | Both clocks higher | p99 higher |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 3 B | 47.05 | +29.78% | +39.13% | +49.43% | 6/8 | 6/8 |
| 4 | 3 B | 47.39 | +39.32% | +24.43% | **+31.48%** | 6/8 | **7/8** |
| 1 | 64 KiB | 48.14 | −26.07% | −31.26% | −32.18% | 1/8 | 4/8 |
| 4 | 64 KiB | 46.43 | −1.31% | −0.17% | −20.65% | 4/8 | 3/8 |

Reviewer `batch_review` independently recomputed all 128 socket rows and checked the build manifests. Every candidate pair saved managed bytes. The percentage columns are medians of
within-pair changes. For the four-client three-byte workload the median
of the eight trial p99s went from 2.30 to 3.06 ms. The median of paired
percent changes uses each trial's own denominator. The identical-build
control in that cell had a −6.61% median p99 change. Elsewhere even
identical builds varied substantially, including +37.98% median p99 at
four clients and 64 KiB.

The [predeclared comparison](https://github.com/davidfowl/wirelab/issues/198)
flags a workload if median paired CPU and wall changes both exceed 5%
and both rise together in at least seven pairs. The separate p99 screen
uses a median rise above 5% and at least seven increases. These are
investigation thresholds. A noisy result cannot establish equivalence.

## Did the small-response signal repeat?

We [repeated](repeat.py) only the three-byte workload, rebuilding both
libraries from the same sources. The [repeat manifest](repeat/sockets.json)
identifies the new builds. Each block runs a stock/stock control and a
stock/hint pair, crossing the two pair orders with the two launch orders
twice. We assigned the client processes CPUs 0 and 2, and the server
and driver coordinator CPUs 3 and 4. They still shared the host, kernel
and CPU quota. Four client processes shared two logical CPUs. Changing
both order and placement makes this a sensitivity check.

| Clients | Pair | Saved B/GET | CPU | Wall | p99 | Both clocks higher | p99 higher |
|---:|---|---:|---:|---:|---:|---:|---:|
| [1](repeat/1.jsonl) | Stock/stock | −0.17 | −9.05% | −11.74% | −23.41% | 3/8 | 3/8 |
| 1 | Stock/hint | 48.45 | +11.62% | +5.08% | −6.23% | 5/8 | 3/8 |
| [4](repeat/4.jsonl) | Stock/stock | 0.07 | −5.94% | −11.04% | −11.42% | 3/8 | 3/8 |
| 4 | Stock/hint | 47.48 | +58.50% | +77.54% | +119.46% | 5/8 | 6/8 |

The four-client median trial p99 rose from 2.41 to 6.64 ms in this
repeat. Six higher pairs fall short of seven. The initial flag stands.
These samples cannot isolate a causal effect from scheduling or runtime
variation. A dedicated host with fixed binaries across repetitions would
help distinguish the two. The [original CPU investigation](https://github.com/davidfowl/wirelab/issues/5)
remains open.

## What can the verification see?

The candidate still passed all 312 fresh and pipelined request cuts in
[check-head-eof.py](../../../../evidence/check-head-eof.py). Lean checked
three read-site arguments and the EOF translation on separate Release
builds of the fixture and public library. Four altered caller decisions
failed the proof. The extractor itself rejected a reversed branch.
[check-conditions.py](../../../../evidence/check-conditions.py) also
confirmed that the fixture still forwards the normalized field tuple and
that changing the If-Match comparison invalidates the caller proof.

We also removed the buffered-CRLF condition from the private hint,
leaving only `count == 0`. All 48 existing field-check replies passed.
The capacity check failed at cut 39, immediately after the first field
with no blank-line byte available. The response was still valid. The
new check detects an allocation decision invisible to the wire tests.

These checks trust the extraction, the .NET runtime and the semantics of
the library operations. The new allocation behavior and timings are
measured. Neither follows from the EOF or comparison proofs.

To reproduce the compiled checks in a disposable checkout, replace
`STOCK` with `HINT` in `src/csharp/Server.cs` using the constants in
[run.py](run.py). Build `verification/inspect` and `src/csharp` in
Release, then run `python evidence/check-conditions.py` and
`python evidence/check-head-eof.py`. These checks require the repository
toolchains and loopback port 18094. The full cross-language release
suite was stopped during build preparation after the p99 flag. No
production source changed.

## Reproduce

Run from the repository root. The [first capture](https://github.com/davidfowl/wirelab/tree/70eee04/bench/dotnet/header_capacity/single) at 70eee04 used Linux x64, SDK 11.0.101,
runtime 11.0.1 and two shared logical CPUs. Other builds and proof checks
ran on separate CPUs under the same four-CPU quota. Namespace creation was
unavailable. The runner used the shared loopback lock for port 18125.
Choose two available CPUs for the first run, four for the repeat and a new directory for each.

```sh
source env.sh
python -m bench.dotnet.header_capacity.single.run --report
python -m bench.dotnet.header_capacity.single.repeat
python -m unittest bench.dotnet.header_capacity.single.test_sockets
python -m bench.dotnet.header_capacity.single.run --check
DOTNET_PROCESSOR_COUNT=2 taskset -c 3,4 python -m bench.dotnet.header_capacity.single.run /tmp/http11-single
python -m bench.paired.tail /tmp/http11-single/ab.csv --control /tmp/http11-single/aa.csv --pairs
DOTNET_PROCESSOR_COUNT=2 python -m bench.dotnet.header_capacity.single.repeat /tmp/http11-repeat --cpus 0 2 3 4
```
