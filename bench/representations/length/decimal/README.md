# What does Count cost?

[Issue #281](https://github.com/davidfowl/wirelab/issues/281) ·
[End-to-end comparison](#whole-server-decision) · [Public framing cases](../../../../tests/library/framing_edges.py)

## Which change earns its cost?

Avoid decoding a string just to read a number. On the shuffled workload,
Latin-1 decoding plus the original parser took 39.75 ns and allocated
28.8 B per call. The #281 byte reader took 17.03 ns and allocated zero.
Parsing an existing string took 17.98 ns with the old parser and 17.77 ns
with #281. All modes using existing strings or bytes allocated zero.

The **Guarded** loop removes a branch for one through eight digits.
The table gives median process ns per call and the
median within-round change against Current for the byte variants. A
[second run](repeat/) rebuilt the same code with matching JIT sizes.
The shared host moved considerably between runs and even between
single-digit cases. Compare the same workload within each rotation.

| Input | Current | Guarded | Paired CPU | Repeat paired CPU |
|---|---:|---:|---:|---:|
| 0 | 2.53 | 2.64 | +5.7% | +3.3% |
| 3 | 4.10 | 4.42 | +7.3% | +1.6% |
| 123 | 4.14 | 3.25 | −19.1% | −9.7% |
| 4096 | 5.92 | 3.92 | −32.5% | −15.6% |
| 65536 | 6.41 | 5.17 | −17.6% | −18.0% |
| 16777216 | 8.20 | 6.57 | −18.6% | −20.8% |
| 0003 | 6.28 | 4.19 | −28.6% | −15.1% |
| 1,024 zeros then 3 | 1,442.63 | 32.23 | −97.7% | −96.6% |
| Shuffled | 17.03 | 17.46 | +2.7% | +1.9% |

Guarded used less process CPU for padded inputs in all 56 comparisons.
Shuffled bytes favored Guarded in only 13 of 28 pairs, then 9 of 28.
On shuffled existing text the paired changes were −2.5% and −0.6%.
No general throughput improvement follows from the component timings.

The JIT emitted 174 bytes for each Current specialization. Guarded shrank
the common method to 159 bytes for byte input and 161 for char input,
adding helpers of 217 and 220 bytes. Compact reduced the common methods
to 79 and 81 bytes, but shuffled byte CPU increased by 5.2% and 4.8%.
Single won the repeated one-digit cases and lost on 123. Suffix kept the
long chain of dependent arithmetic on leading zeros.

## What changes in each version?

[The driver](run.py) reads the actual C# Count bodies at `004050a` and
`fdaa3b0` from local Git history, renames the methods and compiles them
together. It emits one direct-call loop per mode. The [trial](Trial.cs)
supplies the same 16 MiB cap, exception outcomes and five alternatives.

* **OriginalString** starts with a string already available to a handler.
  **DecodeString** starts with bytes and includes the old Latin-1 conversion.
* **Current** uses the #281 generic implementation on bytes or existing
  text. It checks every digit and stops arithmetic above the cap.
* **Suffix** moves the cap test after the arithmetic. After exceeding the
  cap it checks the remaining span for anything outside ASCII 0–9.
* **Bounded** handles up to eight digits without a per-digit cap comparison.
  Longer input skips leading zeros. More than eight significant digits
  means 413 only after checking the entire suffix. The largest eight-digit
  intermediate is 99,999,999, which fits in an Int32.
* **Single** handles a lone digit directly and calls Bounded otherwise.
* **Compact** separates longer spellings and both exception paths from
  the common loop through non-inlined helpers.
* **Guarded** combines the empty and longer-than-eight cases in one unsigned
  comparison. Its helper rejects empty input, skips zeros and checks oversized
  syntax. A nonempty remainder of at most eight digits re-enters Guarded once.

Each mode checks 27 examples before timing. They include 16 MiB exactly,
an oversized decimal followed by a non-digit, empty input, signs, lists,
interior whitespace, non-ASCII and leading zeros. A trailing non-digit
still means 400 even if the prefix already exceeds the cap. Only valid
lengths are timed. The surrounding reader owns field extraction, optional
whitespace trimming, duplicate handling and body admission.

## Reproduce

Run from the repository root with both commits available locally. If
`fdaa3b0` is missing, fetch the public `wirelab-parse-once` branch from
`davidfowl/wirelab`. The trial uses its C# implementation as **Current**.
The server comparison below starts from the older string reader on main.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=1
dir=bench/representations/length/decimal
out=../scratch/decimal-replay
taskset -c 2 python -B "$dir/run.py" "$out"
python -B "$dir/report.py" "$out"
python -B "$dir/report.py"
python -B "$dir/report.py" "$dir/repeat"
```

The [forward](forward.csv) and [reverse](reverse.csv) passes ran in fresh
processes on Linux x86-64, Xeon Platinum 8573C, SDK 11.0.101 and runtime
11.0.1. Tiered compilation was off. Each mode gets 4,096 warmups per case
and each position once per pass. Each sample sums 1,048,576 results, or
8,192 for the long padded input. The checksum must match the input sum.
CPU is process time per call including the loop and input lookup.
Allocations count bytes on the calling thread. Separate FullOpts output
from DOTNET_JitDisasm supplies [native method sizes](sizes.csv), excluding
framework helpers. The driver discards the disassembly. Each CSV row
preserves all 14 CPU and elapsed samples in round order, after checking
that the iteration count, checksum and allocation per call agree.

The mix shuffles 16,384 references to nearly equal numbers of 0, 3, 123,
4096 and 65536 at the start of each round. Both passes use the same
frequencies with different seeds. Padded means 1,024 zeros followed by 3.
Neither synthetic workload estimates a production distribution.

## Whole-server decision

Use the guarded reader in [Server.cs](../../../../src/csharp/Server.cs).
A handler requesting Content-Length gets the original trimmed string.
A route omitting it parses the checked line in place before the next
read. Both paths call the same private decimal reader. The application
API, 16 MiB cap, per-route limits and order of checks are unchanged.

The main saving is avoiding text conversion. On the shuffled workload
GuardedByte took 17.46 ns compared with 39.75 ns including conversion
and 17.03 ns for CurrentByte. The long helper earns its space by bounding
decimal arithmetic at eight digits, including on heavily padded inputs.
Nine significant digits always exceed 16 MiB. We still validate the entire
suffix before returning 413. The bound must be revisited if the global
limit ever reaches 100,000,000 bytes.

[Kestrel's byte reader](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpRequestHeaders.cs#L94-L116)
checks for a duplicate, a decimal first byte and full consumption.
Its [encoding tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/HttpRequestHeadersTests.cs#L697-L738)
also exercise the text boundary. We adopted direct byte parsing on routes
that omit the field. A failed Int64 conversion alone cannot distinguish
valid decimals beyond Int64 from malformed text as WireLab requires.
This is a source comparison. No upstream tests or speed comparisons ran.

### End-to-end evidence

The [same endpoint](../../specialize/Routes.cs) receives the same body
`abc` and two selected X-Trace fields on both builds. The first three
rows change only the spelling of the declared length. The GET and chunked
controls have no Content-Length. The two-client mix cycles eight workloads.
CPU, end RSS and p99 are median within-pair percentage changes across
six pairs. Allocations are process-wide bytes per request from two
separate pairs using GC.GetTotalAllocatedBytes over 4,096 requests.

| Case | Allocated B before → after | CPU 4,096 | CPU 8,192 | RSS 8,192 | p99 8,192 |
|---|---:|---:|---:|---:|---:|
| 3 | 501.6 → 477.7 | −18.2% | −0.3% | +0.2% | −1.7% |
| 00000003 | 518.2 → 477.5 | −0.7% | −4.9% | −0.4% | −5.3% |
| 1,024 zeros then 3 | 2,550.1 → 477.6 | −7.8% | −4.9% | −28.8% | +1.0% |
| GET | 197.4 → 197.8 | +2.6% | −2.5% | +0.9% | −15.9% |
| Chunked | 909.9 → 909.7 | −11.7% | −1.3% | +0.4% | −0.4% |
| Two clients | — | — | −9.2% | −0.1% | −11.0% |

The [first run](serial-64.csv) had large swings even on the controls.
In the [longer run](serial-128.csv), one-digit CPU split three pairs each
way. Padded CPU improved in five of six pairs, with end RSS falling in
all six (median 70,792 → 50,350 KiB). End RSS includes heap growth
and runtime pages. It does not measure live request bytes. The
[mixed workload](mixed.csv) used less CPU in four of six pairs.
The host was shared with compiler work on other CPUs. These measurements
support the [allocation savings](alloc.csv) and the improvement on padded
lengths. They do not establish a general server speedup.

[Release FullOpts sizes](codegen.csv) include a cost outside Count.
The previous 185-byte string loop checked the cap on every digit. The
159-byte byte loop uses an unsigned range check and two LEA instructions
per digit, then one final cap check. The helper adds 217 bytes. Field
grew from 805 to 923 bytes and Session.MoveNext from 10,357 to 10,661.
These sizes exclude runtime helpers. Only complete optimized listings
are counted. The initial short tiered profile missed optimized
methods. Repeating the workloads for 32,768 exchanges per build yielded
Tier1 code for both. Count went from 185 to 151 bytes, the long helper
added 355, Field grew from 1,195 to 1,301 and Session.MoveNext shrank
from 15,049 to 14,991. Both optimized versions removed the per-digit
limit comparison. Tier1 promotion and on-stack replacement depend on
call counts and timing.

A [tiered follow-up](tiered.csv) used the same single CPU affinity
for the server with DOTNET_PROCESSOR_COUNT=2. The one-digit case used
36.3% less CPU, padded used 12.8% more and the GET control used 13.7%
more. Padded p99 rose 23.7% while its end RSS fell 50.8% in paired
comparisons. Even baseline GET CPU ranged widely. These results include
runtime scheduling and compilation. They conflict with the controlled
CPU results and do not predict the four-connection GET comparison in
[#292](https://github.com/davidfowl/wirelab/issues/292). That timed
GET does not carry Content-Length.

### What does the endpoint itself pay?

The [stream probe](EndpointProbe.cs) feeds each request to the public
connection API in one read and validates each selected field, echo,
date and connection close. Sixty-four requests share each connection.
The [first](endpoint.csv) and [repeat](endpoint-repeat.csv) runs use
12 alternating pairs of fresh processes, 4,096 warmups and 32,768 timed
requests per workload. CPU includes GC work. Allocations use the calling
thread and were identical across both runs for each build and workload.

The [control](control.csv) keeps two copies of the baseline and one
candidate warm. One process at a time handles 8,192 requests on CPU 2.
Each process takes each position eight times. The Linux thread clock
excludes other threads. Changes compare the candidate with the average
of both baselines within each round. The last column is the median
absolute gap between those identical builds divided by their mean.

| Zeros before 3 | Selected | B before → after | CPU first | CPU repeat | Thread CPU | Baseline gap |
|---|---|---:|---:|---:|---:|---:|
| 0 | No | 325.88 → 301.88 | −8.6% | −7.8% | +5.8% | 18.2% |
| 0 | Yes | 365.88 → 365.88 | −3.0% | −4.0% | +5.9% | 11.8% |
| 7 | No | 341.88 → 301.88 | +4.1% | +33.1% | −8.5% | 28.7% |
| 7 | Yes | 381.88 → 381.88 | +4.7% | +4.1% | +1.3% | 35.0% |
| 1,024 | No | 2,373.88 → 301.88 | −53.0% | −59.7% | −52.8% | 16.7% |
| 1,024 | Yes | 2,413.88 → 2,413.88 | +23.0% | +12.4% | −39.7% | 5.8% |

Only the unselected long case has a large CPU saving across all three
measurements. The selected long case reversed direction, so the first
two runs' regression remains inconclusive. The controlled run favored
the candidate in 23 of its 24 selected long comparisons. Selecting the
field still costs the full string allocation in every run.

### Replay the server measurements

Use Linux, the SDK and runtime above, and a separate checkout of
`1be28f1` at `../length-before`. The shipping C# baseline is identical
at `88b9833`. Run from the change containing this report. Adjust CPUs
2, 3 and 4 for your machine. Each fresh process
warms up on 1,024 exchanges before timing. The mixed run allows both
clients and the server to share both CPUs. The original timing runs disable tiering. The tiered follow-up
uses 16,384 warmups and 16,384 timed exchanges per process.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
out="$PWD/../scratch/length-server"
module=bench.representations.length.decimal
python -B -m bench.representations.segments.build ../length-before "$out"
python -B -m bench.representations.paths.check "$out" csharp
for build in before after; do
    python -B -m bench.representations.specialize.check "$out/$build" csharp
done
for rounds in 64 128; do
    taskset -c 3 python -B -m "$module.server" "$out" serial --server-cpu 4 --rounds "$rounds" > "$out/serial-$rounds.csv"
done
taskset -c 3 python -B -m "$module.server" "$out" alloc --server-cpu 4 > "$out/alloc.csv"
taskset -c 3,4 python -B -m bench.representations.storage.mixed "$out/before" "$out/after" --engines csharp --cases mixed --rounds 128 > "$out/mixed.csv"
taskset -c 3 python -B -m "$module.server" "$out" tiered --server-cpu 4 --rounds 256 > "$out/tiered.csv"
for file in endpoint endpoint-repeat; do
    taskset -c 2 python -B -m "$module.endpoint" "$out" > "$out/$file.csv"
done
taskset -c 2 python -B -m "$module.endpoint" "$out" --control > "$out/control.csv"
taskset -c 3,4 python -B -m "$module.codegen" "$out" > "$out/codegen.csv"
python -B -m "$module.server_report" "$out"
python -B -m "$module.server_report"
```
