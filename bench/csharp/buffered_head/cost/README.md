# Does the direct line branch save CPU in a complete exchange?

## Decision before measuring

[§673](../) left the direct branch outside the listener. It missed
the final CPU gate and the last 64 KiB pairs both slowed. Is the
saving even visible in a process with no sockets, competing tiering
work or application delay?

Use the exact stock and direct Http11.dll files from the split-read
controls. Load each twice in separate .NET assembly contexts in
the same process. Disable tiering only in this diagnostic process.
Use a complete short head, a 4 KiB field and fifty small fields.
Test both the line loop and a public hosted exchange. Check every
returned line or complete request and response. Require successful
inline completion. Change one expected field byte to challenge the
line comparison. Try stock against itself as a negative control.

Rotate the four copies through each timing position once. Swap
the first build loaded in a second process. Use the middle two process
CPU observations per copy, summed to avoid rounding. Keep §673's
rule on those equal-work sums in each process. Require the costlier
candidate to save at least 10% against the cheaper stock and more
than stock spread, with no increased managed allocation and stable
JIT counts. Keep every timing sample. A line-only win is insufficient
for a server change. Keep all prior socket and suspension results.

## Decision on #295

Keep the shipping line reader. All six complete exchanges missed
the CPU gate, even with inline reads. The line branch alone did
reduce CPU on a short head. For fifty fields the forward saving
looked large enough to matter, but stock CPU on the reversed line
loop ranged from 5,484 to 10,726 ns/head. Even a zero-cost candidate
could barely clear that spread. Test the cost of the complete
field collection next, including parsing and header materialization.

| Input | Line CPU passes in two orders | Exchange passes | Optimistic saving as % of stock exchange CPU, forward / reverse |
|---|---:|---:|---:|
| Short, no padding | 2 | 0 | 5.62 / 8.65 |
| One 4096-byte value | 1 | 0 | −6.51 / 4.14 |
| Fifty 8-byte values | 1 | 0 | 27.98 / 74.49 |

In the short line loop the costlier direct copy against the cheaper
stock fell from 268 to 153 and 244 to 114 process ns/head. For the
optimistic column take the *opposite* extremes, the largest stock
minus the smallest direct line median. Divide by the smallest stock
exchange median, normalizing for count before rounding.
[Budget.lean](Budget.lean) checks the exact inequality on all six
comparisons. If those line costs transfer, stock exchange CPU is at
least the measured minimum and the remaining CPU stays fixed, short
and wide cannot save 10% overall. The example with changed remaining
cost defeats that inference. The experiment does not establish
additivity. Delegates, buffer reuse, copying, caches, GC, code layout
and handler work can all change between paths. The hosted verdict
uses measured CPU directly and [the existing proof](../../../scale/kestrel/fields/replies/Separation.lean).

The four-stock control never passed. Every loaded copy first rejected
a flipped Host byte in its expected lines. All line loops recorded zero
caller allocation. Hosted medians were 465, 8729 and 4865 bytes/request
for short, wide and many respectively. Across each comparison even
the largest candidate allocation stayed within the smallest stock.
One compilation was counted in each of the control and forward wide
hosted comparisons. Neither meets the JIT condition. No samples
were excluded. A single slowest outlier within a copy can move
arbitrarily without changing the CPU median. The tests exercise
this blind spot and show that any extra allocation over the stock
minimum or a JIT count change remains visible.

Codex root independently replayed 452f6800 in a separate archive.
All 48 tests and both Lean decisions agreed, including zero of six
hosted passes, the forward wide compilation and the two short-head
percentages. The native timings are from a single host.

## Scope and replay

Each fixture binds the actual DLL in its own AssemblyLoadContext
and verifies the loaded location. The isolated loop binds internal
Wire.Fill and RequestLine delegates once, resets a MemoryStream per
head and compares every line, including the empty terminator.
The public ServeConnectionAsync path uses [Exchange.cs](../../Exchange.cs)
with the same GET and padding. It checks requests, fields, replies,
the three-byte body and final close in batches of 64. Each job warms
eight batches. Time 32 batches per exchange observation, 512 for
short lines and 128 for padded lines. Forward loads slots 0,1,2,3
and reverse loads 2,3,0,1, swapping which library loads first and
reversing shape and path order. Slots 0 and 3 always use stock.

Linux clock_gettime measures all process CPU around caller-thread
CPU inside a wall clock bracket. Caller allocation excludes other
threads. The process-wide JitInfo delta cannot identify a method or
exclude all concurrent work. The replay checks the schedule, hashes
against the §673 split controls, clock ordering and both Lean decisions.
It trusts the recorded counters and build identity. There are no
sockets, client scheduling, default tiering, retained heap or tail
latency measurements here. No concurrent protocol changed.

```sh
source env.sh
p=bench.csharp.buffered_head.cost
python -B -m unittest "$p.test_report" bench.csharp.buffered_head.test_report bench.csharp.jit_window.test_report bench.csharp.jit_quiet.test_report
python -B -m "$p.report"
```

To repeat on Linux x64 (.NET SDK 11.0.101, runtime 11.0.1,
Lean 4.19.0), follow [§673](../) through its first
`python -B -m "$m.check" "$d"`. Keep that pair and controls.
The measured early directory in the pair contains the direct DLL.
Use a free CPU pair and serialize with any other benchmarks.

```sh
set -e
b=bench/csharp/buffered_head/cost
work=$(mktemp -d)
dotnet build "$b/Cost.csproj" -c Release --disable-build-servers --artifacts-path "$work/project" -p:StockPath="$pair/stock/Http11.dll"
host="$work/project/bin/Cost/release/Cost.dll"
for mode in control forward reverse; do
    DOTNET_TieredCompilation=0 taskset -c 0,1 dotnet "$host" "$pair/stock/Http11.dll" "$pair/early/Http11.dll" "$mode" > "$work/$mode.csv"
done
python -B -m "$p.report" "$work" "$d"
```
