# Does dynamic PGO affect compilation inside the 4,096 GETs?

## Decision before measuring

[§660](../jit_quiet/) left a question open. An increase in the
process compilation counters could have happened entirely during
warmup. On the same .NET 11 store and stock library, keep tiering
enabled but request DOTNET_TieredPGO=0 on just two of four starts.
Profile collection and instrumented recompilation may add work in the
timed interval. Skipping them may also produce worse code. Check the
native tier labels on separate control launches before measuring.
Expect an instrumented initial Session in the default control and
a non-instrumented Tier0 Session with PGO off. No process setting
changes in shipping code.

Use one matched sequence, default, off, off, default. Retain all four
windows per process. At each, sample after the client's ready signal
just before the initial process clocks, then just after the result and
final clocks. Keep both outer readings, the one-second pause and forced
compilation control. Check every reply. Preserve §660's 10% and strict
spread requirement for first, later and cumulative server CPU in both
halves. Do not infer an execution-cost win unless all matching inner
brackets are quiet. A process-wide change cannot justify a library
default. The separate tier controls do not enter the CPU comparisons.

## What changes

The [capture](capture.py) varies one setting for the child process.
[Separate native disassembly summaries](tiers.jsonl) retain the Session
and Watch lines and a digest of each full summary. The two launches
each served the seed PUT and 1,024 warmup and 4,096 measured GETs.
Both used the same .NET 11 store and stock Http11.dll. Session
(2,793 IL bytes) went from Instrumented Tier0, 24,617 code bytes,
to Tier0, 22,270 bytes. Watch (646 IL bytes) went from 2,093 to 1,530
code bytes with the same change of tier. The setting changes the code
used for execution as well as compilation. These controls show the
initial tiers in those launches only. They use separate processes
without the observer and do not demonstrate that a later tier ran.

[The pinned Python driver](../../scale/copy_path/run.py) already
has a scope for optional syscall tracing. In its untraced path we
temporarily replace its empty context manager in the single-threaded
controller. The driver source digest and exactly one entry and exit
are required. That scope starts after warmup and ends before closing
the Go client. Each side uses the same [JitInfo hook](../jit_quiet/Hook.cs.in).
These are observation boundaries.

| Adjacent samples | Includes |
|---|---|
| first → go | Driver start, warmup, ready and initial scheduling and PSS reads |
| go → done | Process clock reads, go command, timed GETs, result notification |
| done → last | Final PSS and scheduling reads, close acknowledgement and driver exit |

[Phases.lean](Phases.lean) partitions each monotone counter delta
across these three intervals. [Quiet.lean](../jit_quiet/Quiet.lean)
checks the inner decision. An inner zero on all three global counters
bounds the observed change within the timed GETs to zero, assuming
fresh monotone samples without resets. A positive inner delta could
still precede the first GET or follow the last. Compilation starting
in warmup can finish in the middle. The counters include runtime
and observer code and cannot identify distinct methods or isolate
JIT CPU. Never subtract compiler ticks from server CPU.

If each counter read falls inside its own monotonic sample and
the client's wall clock covers a contained interval at the same
rate, Lean bounds the excess duration around the timed GETs.
Subtract the client's wall duration from the nearest and farthest
possible sample separations. This only bounds extra elapsed time.

The [replay](report.py) checks the same stock DLL digest in each
row. For the two-slot [workload checks](../early_tier/report.py)
only, the slots identify hashes of the DLL digest plus PGO setting.
Both arms use the same server GC host. Timed CPU uses separate process
clocks for server and client. Matched thread waits can omit short-lived
threads. Scheduling snapshots straddle both hook reads, while process
clocks exclude the reads. The signed difference between matched thread
CPU and process CPU can include that work. Cumulative CPU includes
setup, warmups, pause and the observer through the last outer sample.
PSS samples miss short peaks. Client p99 excludes dialing. The byte
pattern repeats after 256 bytes and cannot distinguish every shift.

## Reproduce

For offline replay with Lean 4.19.0 run these commands.

```sh
source env.sh
m=bench.csharp.jit_window
python -B -m unittest "$m.test_report" bench.csharp.jit_quiet.test_report bench.csharp.early_tier.test_report
python -B -m "$m.report"
```

For fresh runs use Linux x64, .NET SDK 11.0.101, Go 1.27.5
and the §660 stock library, client and observer. Replacement builds
can have different digests. Replay those against the actual files.
The archive uses the hashes from §660. This host denied namespace
creation with EPERM. We coordinated exclusive access via the shared
timing lock and tests.interop port 18125 lock on CPUs 0 and 1.

```sh
set -e
d=$(mktemp -d)
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
python -B -m bench.csharp.session_tier.build "$d/session"
python -B -m bench.scale.copy_path.build "$d/driver"
dotnet build bench/csharp/jit_quiet/Hook.csproj -c Release --disable-build-servers --artifacts-path "$d/hook"
set -- "$d/session/stock" "$d/hook/bin/Hook/release/Hook.dll" "$d/driver/client"
python tools/netns.py taskset -c 0,1 python -B -m "$m.capture" "$@" --probe > "$d/tiers.jsonl"
python -B -m "$m.report" "$d" --probe --rebuilt "$@"
python tools/netns.py taskset -c 0,1 python -B -m "$m.capture" "$@" > "$d/trials.jsonl"
python -B -m "$m.report" "$d" --rebuilt "$@"
```
