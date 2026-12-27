# Which parts of the C# server compile twice?

## Expected behavior

The [Session comparison](../session_tier/) changed the first tier
and missed all six CPU gates. Before changing any other tier, check
whether stock actually compiles Session again during a short
[store run](../early_tier/). Under the single-flag control, expect
one FullOpts compilation for Session. Keep the request loop IL,
store host, inputs, checks and all other runtime defaults the same.
Report the native JIT diagnostic separately from the prior performance
measurements. Repeated compilation alone cannot justify a change to
the shipping server.

Use two stock processes around a single Session-optimized process.
For each, sample the native JIT time CSV length after the seed PUT
and after each of the two fixed windows. Record only completed rows
at those byte positions. Treat these as visibility boundaries.
Cross-check summaries by method and size, never by an assumption
that concurrent compilation reports finish in the same order.
Keep the ordinary four senders, checked bytes and replacement rule.
No new throughput or latency comparison from instrumented code.

## Decision before the Watch-only trial

Stock compiled Watch again but left WriteSide.Try at its initial
tier. Isolate the watcher from [the earlier two-method change](../early_tier/).
Ask for early optimization there alone. Check all method bodies,
hold a handler and keep the eight warmed probes on the worst socket
setting. Expect one FullOpts entry and no Watch OSR recompilation
within the diagnostic windows. This may lose profile feedback.
Use the unchanged short four-process CPU comparison only after those
controls. Keep stock, early, early, stock. Require the costlier
candidate to beat the cheaper stock by at least 10% and more than
the stock spread, separately for first, later and lifetime CPU
including startup and both warmups. Any stall rejects the candidate.

## What compiled again?

All four diagnostic launches served a PUT followed by two windows
of four concurrent senders with 64 KiB responses. Each window
checked 4,096 GETs after 1,024 and 8,192 warmup GETs respectively.
The [capture](capture.py) enables JitDisasmSummary and JitTimeLogCsv.
The first three launches reused the exact [§651 binaries](../session_tier/build.txt).
The last replaces only the Watch optimization flag. Each row links
the launch manifest, two raw compressed logs and all three file cuts.
The numbers in the second column count complete CSV rows visible at
the end of setup, first window and second window, cumulatively.

| Launch | All visible compilations | Initial Watch bytes | Extra Watch bytes | Extra Watch Total Cycles |
|---|---|---:|---:|---:|
| [0 · Stock](0/) | 297 / 379 / 549 | 2,093 | 9,050 | 114,657,114 |
| [1 · Early Session](1/) | 273 / 390 / 572 | 1,918 | 18,518 | 127,558,431 |
| [2 · Stock](2/) | 296 / 332 / 473 | 2,093 | 18,513 | 170,454,492 |
| [3 · Early Watch](3/) | 295 / 401 / 607 | 1,026 | 0 | 0 |

In these logs Session compiled once, to 24,617 bytes under Instrumented
Tier0 or 17,257 under FullOpts in launch 1. WriteSide.Try compiled once
under Instrumented Tier0 in every launch. RequestLine compiled twice,
from Tier0 to Instrumented Tier0, 876 then 936 bytes. This is a
different transition from the on-stack replacement (OSR) seen in Watch.
The extra Watch entries appeared after the first CSV cut following
measured GETs. They carry Tier1-OSR with Synthesized PGO. No measured
dynamic profile improvement follows from this label. The FullOpts
Watch build may also lose profile feedback.

The CSV clock is a compiler diagnostic. We keep Total Cycles in
the reported units. It can include preemption. We cannot convert
those values into CPU spent by this server on its requests. Logging,
file buffering and work already in progress at a boundary can move
an observation between cuts. No assumption of a complete flush on
termination. The logs cannot show that all generated code executed
or remained resident.

## Where does OSR occur?

[Map.cs.in](Map.cs.in) checks each DLL's CodeView identifier and stamp
against its portable PDB and the document hash against the source.
The [stock](stock.map), [Session](early.map) and [Watch](watch.map)
maps have the same digest for the 646 IL bytes of Watch. Passing the
stock source for the last one failed with a source mismatch as expected.

* Offset 0x152 maps to the [event scan under the lock](https://github.com/davidfowl/wirelab/blob/af1ead2198aa13c71e286088e3499e8ffdc15748/src/csharp/SocketWatch.cs#L196-L209).
  Launches 1 and 2 emitted 9,307 and 9,291 extra bytes there.
* Offset 0x1f9 maps to [Batch.Take and side dispatch](https://github.com/davidfowl/wirelab/blob/af1ead2198aa13c71e286088e3499e8ffdc15748/src/csharp/SocketWatch.cs#L216-L231).
  Launches 0, 1 and 2 emitted 9,050, 9,211 and 9,222 extra bytes.

The [reader](records.py) verifies digests, compares multisets of
2,201 entries by method with arguments, IL size and executable size,
and requires a unique match for each of the four methods above.
Concurrent log order can differ. The summary omits return type and
receiver information. Other methods can collide even with sizes.
For instance Wire.Listen has two identical summary signatures but
different IL lengths. A name alone can misidentify a repeat.

[Controls](test_records.py) reject a changed size, missing or ambiguous
record, wrong library and unexpected second Watch compilation. Reversing
the summary order passes, as intended. Changing a cycle by one passes
the join itself. The separate file digest catches it unless updated.
We trust the compiler's identities, PDB mapping, clock source and file
snapshots. No protocol, concurrency or release decision changes.
Native Rattle and Blood have no corresponding .NET tier transition.

## Keep the current watcher

The [temporary build](build.py) kept all 906 method bodies equal and
changed one implementation flag. Comparing stock to itself failed with
exit 42. Each library served [8/8 warmed probes](dispatch.jsonl) in
two seconds with one separate blocking handler in the single socket
thread configuration. New accepts and the full dispatch matrix are
outside this control. The [clean launches](trials.jsonl) have no JIT
diagnostic settings. All 32,768 measured GETs passed byte and protocol
checks. These bodies repeat after 256 bytes and can hide certain shifts.

First → later CPU and matched runnable wait in µs per GET. Lifetime
charges setup and both warmups over 17,408 GETs. PSS is the largest
sample during either window, in KiB. It can miss peaks and does not
measure allocation volume. Client p99 excludes redial time.

| Library | Server CPU | Lifetime CPU | Client CPU | Client wait | p99 ms | PSS |
|---|---|---:|---|---|---|---:|
| Stock | 224.92 → 210.61 | 349.22 | 121.48 → 79.21 | 218.34 → 199.92 | 9.91 → 8.24 | 44,981 |
| Early Watch | 86.27 → 204.29 | 130.88 | 47.51 → 89.14 | 82.10 → 220.92 | 2.45 → 10.08 | 40,267 |
| Early Watch | 275.03 → 123.55 | 159.76 | 146.37 → 46.83 | 269.28 → 112.03 | 16.62 → 4.78 | 41,378 |
| Stock | 51.95 → 62.77 | 122.16 | 37.67 → 39.72 | 47.17 → 55.39 | 1.69 → 1.94 | 43,176 |

Lifetime CPU fell 62.52% in one pair and rose 30.78% in the other.
The [original Lean rule](../../scale/kestrel/fields/replies/Separation.lean)
rejects all three comparisons. [Spread.lean](Spread.lean) explains
why. In each comparison even zero candidate CPU would fail, since
the larger stock observation was at least twice the smaller one.
This assumes equal work counts and nonnegative process CPU. The
short comparison cannot assign an effect to Watch. Keep #295 open.
The next useful measurement is how often the second optimized body
runs, alongside CPU for serving requests after compilation settles.
No fresh production reference, Native AOT run or sustained work.

## Reproduce

Linux x64, .NET SDK 11.0.101 with runtime async and server GC,
Go 1.27.5 and Lean 4.19.0. The store and library sources at
af1ead21 were unchanged at 96e0be63. This host denied network
namespaces with EPERM. We used a shared timing lock, the interop
port 18125 lock and ephemeral callback ports. Other builds can
share the host quota. Codex root independently ran 18 tests,
both Lean checks and the trace replay in a separate ce66a31c archive.
That confirmed the OSR entries and all CPU decisions. No independent
live timing.

Replay the archived observations offline.

```sh
source env.sh
m=bench.csharp.jit_repeat
python -B -m unittest "$m.test_records" bench.csharp.early_tier.test_report
python -B -m "$m.report"
```

To obtain fresh measurements, run these commands in the same shell.
Use a fresh output directory for each attempt. New JIT timings may
produce different tiers or ambiguous joins. Keep those observations
and investigate any failed checks before comparing CPU.

```sh
set -e
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
d=$(mktemp -d)
b=bench/csharp/jit_repeat
python -B -m bench.csharp.session_tier.build "$d/session"
python -B -m "$m.build" "$d/session" "$d/watch"
dotnet build "$b/Map.csproj" -c Release --disable-build-servers --artifacts-path "$d/map"
reader="$d/map/bin/Map/release/Map.dll"
for arm in stock early; do
    dotnet "$reader" "$d/session/$arm/Http11.dll" "$d/session/tree/src/csharp/SocketWatch.cs" > "$d/$arm.map"
done
dotnet "$reader" "$d/watch/early/Http11.dll" "$d/watch/tree/src/csharp/SocketWatch.cs" > "$d/watch.map"
python -B -m bench.scale.copy_path.build "$d/driver"
run_probe() { python tools/netns.py taskset -c 0,1 python -B -m "$@"; }
for i in 0 1 2; do
    run_probe "$m.capture" "$d/session" "$d/driver/client" "$d/$i" "$i"
done
run_probe "$m.dispatch" "$d/watch" > "$d/dispatch.jsonl"
run_probe "$m.capture" "$d/watch" "$d/driver/client" "$d/3" 3
python -B -m "$m.check" "$d" "$d/session" "$d/watch"
run_probe bench.csharp.early_tier.run "$d/watch" "$d/driver/client" > "$d/trials.jsonl"
python -B -m "$m.report" "$d"
```
