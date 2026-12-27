# Can completed lines skip a second async wrapper?

## Local decision before building

The [§655 native traces](../jit_repeat/) show the .NET 11
runtime-async method Wire.RequestLine compiling twice. It runs
for the start line and every header, even when Wire.LineBytes
already has the result. Keep the same parser and limits. In a
disposable server build, return the original ValueTask on success.
For every other completion state, await it once inside the original
exception translation. No protocol, dispatch, socket or timer
change is intended. Only the performance of ordinary traffic is
at issue here.

Require the same stock host and client and .NET defaults. Check
a complete Host field delivered in two reads with zero, one or
both reads suspended. Withhold the second fragment in a controlled
build that drops the pending result. Expect the original fixture to
notice. Keep the controls out of the paired CPU comparison.

Repeat the §664 four starts with the candidate in the middle two
slots. Keep all four fixed windows, 10% and strict spread tests and
the requirement for matching flat compilation counters before any
execution-cost inference. For each window, count only matched thread
CPU observed strictly inside the Go client's wall interval. Keep
the outer process CPU as the decision clock. Report missing interior
samples. Independent replay and further coverage would be needed
before changing any shipping code.

## Decision after the first control

The [first build](controls.jsonl) added 128 bytes per request on
field suspension, so do not time it. Try the same branch as
ReadLineBytes, using TryBufferedLine and forwarding its stop offset
to ReadMore on a miss. Keep the existing catch clauses around
ReadMore. Never rescan a partially buffered line. Require the split
controls to pass with no allocation increase over stock in all four
modes before the paired comparison.

## Allocation and native code

Both variants use the existing [buffered-line parser](../../../src/csharp/Wire.cs)
at f3472cbd. The [direct variant](direct.py) repeats the branch
from ReadLineBytes at the server entry. On a hit, the returned
memory and cursor come from TryBufferedLine. On a miss, ReadMore
takes the same cap and stop as before. No change to shared code or
the client. This assumes the initial buffer probe has no I/O error
to translate. The [prior parser proof](../../../lean/BufferedLine.lean)
does not prove the new caller or its exceptions.

The [split fixture](../SuspendedReadProbe.cs) checks two reads
per request, continuation registrations, handler inputs and replies.
Each case measures 8,192 requests on 128 connections. Managed bytes
per request on the fixture's single thread are shown below. The first
fragment ends in the middle of Host.

| Build | Inline | First suspended | Second suspended | Both suspended |
|---|---:|---:|---:|---:|
| Stock | 289 | 403.75 | 595.75 | 699.75 |
| Pass ValueTask | 289 | 403.75 | 723.75 | 827.75 |
| [Pass offset](direct.jsonl) | 289 | 403.75 | 595.75 | 699.75 |

The native Tier0 body for RequestLine was 876, 308 and 312 bytes
respectively. The helpers in the two alternatives compiled to 905
and 887 more bytes. Smaller entry code alone buys no speed guarantee.
Dropping a pending result passed inline and first-only suspension
and failed in the second-only case with an unexpected response.
Both [held-handler checks](held.jsonl) completed 8/8 warmed peers
within two seconds. No claim about fresh accepts or all split points.

[Build rows](builds.txt) give the arm name and SHA-256 of Server.cs,
Http11.dll and the common checker. The harness slot `early` means
the first shortcut in controls.jsonl and the direct build in the
separate pair directory used for direct.jsonl, held.jsonl and
trials.jsonl. The library digests distinguish the two. All timing
uses the stock host and its server GC configuration.

## CPU decision

The [four launches](trials.jsonl) each served 34,816 GETs with
64 KiB replies, including warmups. Columns give server CPU in
µs/GET. The cumulative columns also include startup and warmups.

| Process | First | Later | Through two | After pause | Last | Through four |
|---|---:|---:|---:|---:|---:|---:|
| Stock | 94.61 | 83.43 | 116.59 | 71.94 | 38.05 | 100.51 |
| Direct | 64.44 | 66.61 | 83.04 | 67.58 | 38.23 | 81.14 |
| Direct | 62.24 | 45.45 | 68.80 | 107.68 | 57.14 | 84.19 |
| Stock | 88.41 | 61.04 | 118.94 | 133.73 | 54.52 | 133.83 |

Only first and cumulative through two passed. Through four, the
slower direct copy beat the cheaper stock by 16.32 µs, less than
the stock spread of 33.32 µs. Both final-window pairs slowed down.
Keep stock and #295 open. The next useful test is a same-process
control on complete buffered requests with fixed code generation
to isolate the cost per line before another socket comparison.

The Go client's CPU ranged from 22.26 to 78.85 µs/GET. Matched
client runnable wait ranged from 35.83 to 136.40 µs/GET. Client
p99 excluding dials spanned 1.24–4.93 ms. Peak sampled PSS was
47,098 KiB. Samples can miss peaks and thread exits. The byte
pattern repeats after 256 bytes, so some shifts can escape detection.
No fresh reference, independent live timing, full suite or sustained
load. No shipping change.

## Which CPU was inside the client interval?

[The scope](capture.py) opens before the controller reads the
initial process clocks and sends go. It closes after the reply and
final clocks. The [pinned driver](../../scale/main.go) starts its
wall clock after go and stops before reporting. Given controller span
S and client duration W, the latest client start is S − W and its
earliest stop is W, relative to scope entry. Require both sample
endpoints strictly inside those limits. [Interior.lean](Interior.lean)
checks the rule on each observation, assuming common clock rates,
no timestamp uncertainty and current, monotone accounting.

Each 25 ms PSS poll also samples CPU and runnable wait. Ordinals
represent task identities matched by pid, tid and Linux start tick
within each window. Only identities present at every accepted poll
contribute. With fewer than two samples report no measurement.
The process clock starts earlier and stops later than the interior
samples. The additional polls can perturb scheduling.

All 152 polls qualified, with 5–17 per window. Seven windows
had no continuous watch identity. That leaves watch CPU unknown
in those windows. A named .NET Tiered JIT thread matched in all
16 windows and recorded between 14,251 and 136,285,929 ns of
scheduled CPU. In the one window with flat JitInfo counters it
still recorded 25,568 ns inside the client interval. Names cannot
establish what code ran. This does not attribute server CPU to JIT
compilation or certify a steady workload. No change to concurrency
or dispatch policy.

## Reproduction

Codex root independently reproduced all 41 tests and the CPU and
Lean decisions on 7e664dde. Field placement, split points and
translation at the limits are outside these controls. The replay
trusts the build and recorded task identities. It cannot detect a
systematic relabeling or authenticate the compiler output.

```sh
source env.sh
m=bench.csharp.buffered_head
python -B -m unittest "$m.test_report" bench.csharp.jit_window.test_report bench.csharp.jit_quiet.test_report
python -B -m "$m.report"
```

To reproduce the native experiment on Linux x64 use .NET SDK
11.0.101, Go 1.27.5 and Lean 4.19.0. The original trial reused
the §660 hook and pinned Go driver. Use fresh scratch paths.
The initial checker build missed ChunkLineProbe.cs, corrected
before any measurements. The host denied namespace creation with
EPERM, so we coordinated exclusive use of the fixed port and
shared timing lock on CPUs 0 and 1.

```sh
set -e
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
d=$(mktemp -d)
python -B -m "$m.build" "$d/build" > "$d/compile.log"
grep -E '^(stock|early|dropped) ' "$d/compile.log" > "$d/builds.txt"
python -B -m "$m.control" "$d/build" > "$d/controls.jsonl"
python -B -m "$m.direct" "$d/build" > "$d/direct.log"
grep '^direct ' "$d/direct.log" >> "$d/builds.txt"
pair="$d/build/pair"
python -B -m "$m.control" "$pair" --direct > "$d/direct.jsonl"
python -B -m "$m.check" "$d"
python -B -m bench.scale.copy_path.build "$d/driver"
dotnet build bench/csharp/jit_quiet/Hook.csproj -c Release --disable-build-servers --artifacts-path "$d/hook"
hook="$d/hook/bin/Hook/release/Hook.dll"
python tools/netns.py taskset -c 0,1 python -B -m "$m.control" "$pair" --held > "$d/held.jsonl"
python tools/netns.py taskset -c 0,1 python -B -m "$m.capture" "$pair" "$hook" "$d/driver/client" > "$d/trials.jsonl"
python -B -m "$m.report" "$d" "$hook"
```
