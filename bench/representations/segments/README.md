# How much does a split line cost?

[Issue #286](https://github.com/davidfowl/wirelab/issues/286) ·
[Parser checks](../../../evidence/LINES.md#can-the-c-reader-skip-the-byte-loop) ·
[Earlier field and URI work](../../csharp/scans/)

The existing C# reader on public main `004050a` already borrowed complete
lines. When a field crossed a receive boundary the reader searched for a
stop byte, discarded the search result and restarted the line byte by byte.
That made the cost depend on where a socket read happened to end.

[Wire.cs](../../../src/csharp/Wire.cs) now returns the first stop index even
when there is no complete line. It copies runs of checked content only up
to the remaining allowance. The table still decides each stop, single-byte
refill, first excess byte and byte immediately after CR. An already-buffered
complete line returns synchronously. Only a miss enters the pooled async
reader. Both client and server use the helper. No public API changes.

The input array is rented once per connection. A second array is rented
on the first split that needs saved content. A complete line borrows its
memory only until the next read. The connection clears both arrays on
return. The [reader probe](reader/) measured the same 8,192 bytes of input
capacity, plus 8,192 for a split, and zero allocations after warmup.
[Release state sizes](state.csv) stayed at 400 bytes for Session, 88 for
RequestLine and 64 for Fill. The pooled async fallback grew from 64 to
72 bytes. This is the value type's size, separate from the cost of a
suspension, a pool miss or a connection.

## Where the work went

The first trial handled CR and LF separately. We kept the original switch
instead so one-byte refills still go straight through the table. That
[second trial](inline/trial.patch) kept all code inside ReadLineBytes.
It cut CPU by 96.2% on a long line split in half but added 8.7% on the
tiny contiguous control. The [same loopback suite](inline/) includes both
the 22.2% small pipeline increase and its reversal to −8.2% in the repeat.
The third version also moved the buffered hit outside the async method.

The [controlled stream](reader/Program.cs) calls the actual Release reader,
checks the result and consumes a second line. Each row shows median thread
CPU in nanoseconds per pair of lines on CPU 2. The percentage is the median
of the six within-pair changes, so it can differ from the ratio of medians.
The final column gives the change in the first comparison on CPU 1.

| Input | Before | After | [Repeat](reader/repeat.csv) | [First run](reader/results.csv) |
|---|---:|---:|---:|---:|
| 4 bytes together | 145 | 125 | −15.5% | −17.6% |
| 4 bytes split | 213 | 201 | −8.6% | −3.4% |
| 4 KiB together | 570 | 567 | +1.7% | +14.3% |
| 4 KiB in halves | 18,788 | 697 | −96.3% | −96.4% |
| 4 KiB in 64-byte reads | 22,406 | 4,180 | −81.5% | −82.5% |
| 4 KiB split at CR/LF | 19,056 | 677 | −96.4% | −96.5% |
| 4 KiB one byte at a time | 201,496 | 208,335 | +3.2% | +7.4% |

The long contiguous control split evenly in both runs. The one-byte
control was slower in five pairs then three. Extra checks per refill can
cost CPU when there is no run to copy. There was no memory saving.

## Whole requests

[The controlled exchange](exchanges.py) uses the public ServeConnectionAsync
API and the same [validating handler](../../csharp/Exchange.cs) for both
builds. It varies only the maximum read size for a GET with one 4 KiB
field value. Each fresh process handles 2,048 warmups and 8,192 measured
requests per width. Two alternating pairs form one group. A slower group
means the candidate used more CPU on average than the baseline across the
two pairs. Both builds allocated 8,800.875 B/exchange at every width.
The handler owns its decoded field, unlike the fixed endpoint below.

| Max read | Before µs | After µs | [Slower groups](exchanges.csv) |
|---|---:|---:|---:|
| 8,192 bytes | 14.283 | 12.933 | 3/8 |
| 2,048 bytes | 37.550 | 16.299 | 1/8 |
| 64 bytes | 31.217 | 10.723 | 0/8 |
| 16 bytes | 44.125 | 24.940 | 0/8 |

The long split improvement survived request parsing, dispatch, writing
the reply and checking the response. These reads complete synchronously.
The 8,192-byte control need not split. Compare within rows as process CPU
also includes runtime and GC work.

The [original nine workloads](scans.csv) had identical managed allocation
within each workload. The public handler serving a short GET one byte per
read took 5.714 → 5.955 µs. Seven of eight groups were slower, but none
exceeded both same-build gaps. See the [existing repeat screen](../../csharp/scans/#does-a-slowdown-repeat).
All timing comparisons ran under a four-CPU quota shared with toolchain
builds. Scheduling and throttling affected p99. The first inline trial
overlapped the busiest build period. Compare each candidate with its
own interleaved control.

## Loopback exchanges

Each pair uses fresh server processes. The six pairs alternate build order,
rotate the starting case and warm for 1,024 requests. Serial samples and
two-send samples use 4,096 exchanges. The two sends split before the first
custom field colon with TCP_NODELAY. TCP can coalesce them. Pipelines
submit batches of 16, measuring each response from the start of the batch.
The first pipeline uses 8,192 exchanges and the repeat uses 16,384. The
[mixed workload](../storage/mixed.py) uses two clients and 8,192 exchanges.
Separate instrumented processes count managed bytes between handler entries.
Each CSV includes both builds. Reported changes use median paired ratios.

[Serial GET](serial.csv) changed −0.4% CPU and 197.58 → 198.67 allocated
bytes. [Two sends](split.csv) with long names used 3.9% less CPU. The
[longer pipeline](repeat.csv) with 32 unused fields improved 7.2% CPU
and 23.2% p99. Long-name pipeline p99 rose 149.6% then 13.1%. The fixed
echo rose 23.6% CPU, then 1.5% in the [longer controls](controls.csv)
where each build won three pairs. Chunked echo changed +10.3% then +1.6%.
The large selected field changed −0.9% then +7.7%.

Mixed CPU changed +5.6% then −6.7% in the [longer run](concurrent.csv).
Mixed p99 rose 31.3% then 13.8%. The [16-pair confirmation](confirm.csv)
gave −4.0% CPU (9/16 lower), +2.7% p99 (7/16 lower) and +0.6% RSS
(61,212 → 61,388 KiB). The tail remains a reason to repeat under
dedicated load. The decision rests on reproducible savings for long
fragmented inputs. These runs do not establish a general speedup.

## What did the JIT emit?

[Static counts](codegen.csv) come from separate untimed runs on an Intel
Xeon Platinum 8573C. FullOpts previously began the async builder in
ReadLineBytes on every call. The new entry calls BufferedLength and returns
a completed ValueTask on a hit. Only a miss calls ReadMore. Its MoveNext
has a call to SpanHelpers.Memmove for the checked run. The original
MoveNext contained a scalar byte copy. Range failure helpers remain in
both versions. A static site count cannot tell how often a branch fires.

With tiering enabled the JIT generated 32-byte shuffle loops in both
builds. It inlined the search into more callers in this run. LineBytes
grew from 511 to 974 machine-code bytes. Profiles can change that choice.
Only complete optimized bodies are counted. One incomplete Session OSR
listing was omitted. The split fallback reached instrumented Tier0 in
this capture. No Tier1 result is claimed for that fallback.

FullOpts generated 10,314 bytes for Session.MoveNext, 1,578 for
Pump.MoveNext, 1,201 for ParseRequestLine and 805 for Field in both
builds. The synchronous non-null result path in Pump.MoveNext includes
a task allocation site. Measure that separately from line scanning.

## Why keep a scalar method check in Server.cs?

[The separate trial](method/trial.patch) used the existing token set for
the verb and one new search set for visible target bytes except #. The
[driver](method/run.py) extracts the actual parser body from the baseline
and rotates the original, method-only, target-only and combined versions.
It checks all 256 byte classifications and the returned tuple for each
case. This is an isolated parser measurement.

The method-only version reduced CPU by 82.0% and 78.7% for a synthetic
4 KiB method and by 14.6% and 8.9% for M-SEARCH. Ordinary GET increased
1.5% and 4.1%, POST increased 2.3% and 1.4%. The target-only trial improved
/control/links but changed a 4 KiB target by −6.1% then +2.8%. The combined
trial lost all eight ordinary GET repeats. Allocation did not change.
Keep the current method and target checks. Revisit long extension methods
if profiles show enough of them to justify another branch.

## Reproduce

The recorded builds used .NET SDK 11.0.101 and runtime 11.0.1 on Linux
x86-64 with tiering disabled for timing. Adjust logical CPU numbers to the
host. Run commands from the study checkout. Replaying the archived samples
only needs Python.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=2
python -B -m bench.representations.segments.report
dir=bench/representations/segments
out=$(mktemp -d)
base=$out/base
git worktree add --detach "$base" 004050a
python -B -m bench.representations.segments.build "$base" "$out"
python -B "$dir/reader/run.py" "$base" . "$out/reader" "$out/reader.csv" --cpu 2
for cpu in 2 0; do
    taskset -c "$cpu" python -B "$dir/method/run.py" > "$out/method-$cpu.csv"
done
echo build,method,bytes > "$out/state.csv"
for v in before after; do
    dotnet run -c Release --file "$dir/State.cs" -- "$out/$v/csharp/Http11.dll" | sed "s/^/$v,/" >> "$out/state.csv"
    python -B -m bench.representations.specialize.check "$out/$v" csharp
done
python -B -m bench.representations.paths.check "$out" csharp
taskset -c 2 python -B -m bench.representations.segments.exchanges "$out" > "$out/exchanges.csv"
dotnet build bench/csharp -c Release -p:AllowUnsafeBlocks=false
mkdir -p "$out/original"
cp bench/csharp/bin/Release/net11.0/AllocationProbe.* "$out/original/"
cp "$out/before/csharp/Http11.dll" "$out/original/"
taskset -c 2 python -B -m bench.allocations "$out/original" --scans --rounds 256 --trials 16 > "$out/scans.csv"
python -B bench/csharp/scans/repeat.py "$out/scans.csv"
for mode in pipeline split serial alloc; do
    rounds=64
    if [[ $mode == pipeline ]]; then rounds=128; fi
    taskset -c 3 python -B -m bench.representations.segments.run "$out" "$mode" \
        --server-cpu 4 --rounds "$rounds" > "$out/$mode.csv"
done
taskset -c 3,4 python -B -m bench.representations.storage.mixed "$out/before" "$out/after" \
    --engines csharp --cases mixed --rounds 128 > "$out/mixed.csv"
taskset -c 3 python -B -m bench.representations.segments.run "$out" pipeline \
    --server-cpu 4 --rounds 256 > "$out/repeat.csv"
taskset -c 3 python -B -m bench.representations.segments.run "$out" controls \
    --server-cpu 4 --rounds 128 > "$out/controls.csv"
for run in concurrent confirm; do
    rounds=256
    pairs=6
    if [[ $run == confirm ]]; then rounds=128; pairs=16; fi
    taskset -c 3,4 python -B -m bench.representations.storage.mixed "$out/before" "$out/after" \
        --engines csharp --cases mixed --rounds "$rounds" --pairs "$pairs" > "$out/$run.csv"
done
python -B -m bench.representations.segments.report "$out"
for v in before after; do
    mkdir -p "$out/jit/$v"
    cp "$out/original"/AllocationProbe.* "$out/jit/$v/"
    cp "$out/$v/csharp/Http11.dll" "$out/jit/$v/"
    for tier in 0 1; do
        DOTNET_TieredCompilation=$tier DOTNET_JitDisasm='Wire:* *MoveNext*' \
        DOTNET_JitDisasmAssemblies=Http11 DOTNET_JitStdOutFile="$out/jit/$v/$tier.asm" \
        taskset -c 2 dotnet "$out/jit/$v/AllocationProbe.dll" --scans 128
    done
done
python -B "$dir/codegen.py" "$out/jit"
```

To repeat the second trial, use a separate copy of `004050a` and apply
`inline/trial.patch` to that copy. Supply it as the candidate source in
the build driver and reader probe. Both trial patches are independent.

## Behavioral checks

```bash
bash scripts/ci/server.sh csharp
python -B evidence/check-buffered-line.py
python -B evidence/check-request-line.py
python -B evidence/check-line-control.py
for suite in framing_edges early_refusal cve_public; do
    python -B -m "tests.library.$suite" csharp
done
checks=tests/library/csharp/bin/Release/net11.0/Checks.dll
for suite in request-line chunk-line field-names request-deadline response-deadline pipeline span-checks; do
    dotnet "$checks" "$suite"
done
DOTNET_EnableHWIntrinsic=0 dotnet "$checks" span-checks
```

The [proof and its assumptions](../../../evidence/LINES.md#what-the-new-proof-covers)
cover the search table, helper and bounded copy model. The tests exercise
actual buffer reuse, reads that suspend and the cursor after a line ends.
