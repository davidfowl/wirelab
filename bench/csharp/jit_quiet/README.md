# Does compilation settle in the Watch comparison?

## Local decision before measuring

Revisit [§655](../jit_repeat/) without changing the server or substituting a
different tier policy. Under the same store workload, does the high CPU persist
when the runtime reports no additional compilations? Only count a window as
quiet if **all** process JitInfo counters (methods, IL bytes and compilation
ticks) are unchanged across a bracket containing the entire round, including
warmup and client startup and shutdown. Any positive delta outside the measured
GETs can veto quiet. A change does not locate the work inside the GETs.

Keep both fixed windows in stock, early Watch, early Watch, stock order.
Then, inside each of those same processes, allow a one-second idle pause and
repeat the same two windows once. No waiting until a favorable interval or
discarding noisy samples. Challenge the observer with a first call to a fresh,
non-inlined method after the last reading. Require positive process and local
method counts and process IL bytes across that control. Keep server CPU,
client CPU, runnable waits, latency and memory separate. Preserve the original
10% and spread gates. Make no new timing recommendation unless all four
matching windows are quiet, and no production change based on an instrumented
run alone.

## What is observed

The [startup hook](Hook.cs.in) reads process JitInfo method count,
IL bytes and compilation time (100 ns ticks) sequentially on a dedicated
thread in response to each command. The fourth counter is this thread's
own method count. No observer polling during the driver call. The
[capture](capture.py) checks each response tag. It brackets each read
with Linux monotonic timestamps relative to a point after the listener
comes up. The first snapshot primes the output path. The last command
calls Positive once, after all windows. That control can detect a stuck
counter. It cannot identify which methods the runtime counted.

The [replay](report.py) requires the first snapshot to finish before
the last starts, with enough room in between for the client's measured
wall time. The actual ordering around the driver follows from the
synchronous call in capture.py. The two process clocks cover the
measured 4,096 GETs only. The enclosing snapshots also cover client
creation, 1,024 or 8,192 warmup GETs, connection replacement and client
exit. Cumulative CPU uses the server's lifetime to the end of either
two or four windows, including the observer, setup, warmups and any
work during the pause. Process CPU includes runtime and GC. Never
subtract compiler ticks or count a named tiering thread as all JIT CPU.

[Quiet.lean](Quiet.lean) checks the 20 observed triples of counter
deltas. For a monotone counter with up-to-date readings, the inner delta
cannot exceed the enclosing delta. A quiet bracket therefore excludes
reported counter progress within it. This assumption applies separately
to each counter. No atomic multi-counter read is needed. Activity
finishing before the first timed GET can change an outer reading
without changing the inner one. Activity still in progress or reported
late can escape detection. No claim about which compiled method ran,
how many times, what fraction of CPU it took or whether JIT work stopped
permanently. This is an observation rule with no server concurrency
or protocol change.

The linked [§655 controls](../jit_repeat/) apply to the archived store,
client and libraries. A new hook changes timing and can itself trigger
compilation. Linux schedstat totals cover matched threads only. Sampled
PSS can miss peaks and does not measure allocation. As before, the
client checks every response against the 256-byte repeating pattern,
which can miss whole-period shifts. Client p99 excludes redial time.
The release gates, including the production comparison in #295, stay
open. No new production reference or sustained run.

## Single-tier control policy

None of the original 16 brackets were quiet. Before changing any warmup
or server, run the same sequence once with DOTNET_TieredCompilation=0
in the stock child only. This tests whether a quiet observation is
possible after the first use of this hook and workload. Include the same
positive control. Keep this result outside both timing comparisons.
Do not drop it or retry if all four brackets still show movement.

## Outcome

Every default-tier bracket reported an increase. Even between the
second and third calls, with the one-second pause, process counts
grew by 617–670. The .NET 11 JitInfo reference describes method
compilations, with no guarantee of distinct methods. Its global totals
include runtime and observer activity. The dedicated thread's count
did not change in any measured bracket and its matched CPU was zero
during the timed GETs. This does not exclude compilation triggered
by the hook elsewhere. All five final controls added one method
locally and globally and four IL bytes globally.

| Process | Method deltas in order | Pause | Server CPU µs/GET | Cumulative µs/GET |
|---|---|---:|---|---:|
| Stock | 51, 167, 84, 197 | 670 | 91.57, 138.08, 74.23, 107.53 | 122.77 |
| Early Watch | 27, 150, 161, 166 | 617 | 78.88, 79.96, 182.17, 66.39 | 106.80 |
| Early Watch | 21, 212, 128, 112 | 646 | 65.11, 234.78, 149.12, 74.29 | 124.58 |
| Stock | 37, 121, 50, 295 | 633 | 53.33, 74.45, 129.49, 126.81 | 133.60 |

The final 4,096 measured GETs gave the only CPU win, down 38.26%
and 41.42% against the two stock copies. In the preceding window
both pairs lost. Both cumulative gates missed, including the full
34,816 GETs per process. All six comparisons had enough separation
between zero and the cheaper stock to clear the spread in principle.
Client CPU ranged from 27.94 to 107.96 µs/GET and matched client
wait from 52.54 to 241.92 µs/GET. Client p99 ranged from 1.65 to
8.65 ms. Sampled PSS peaked at 48,919 KiB.

The [single-tier control](single.jsonl) recorded 28 more methods
in its first bracket and three quiet brackets after that. This
demonstrates observer sensitivity. Disabling tiering changes the
generated code and runtime behavior. The control cannot stand in
for quiet execution with defaults. Keep the current Watch policy.
The next narrower question is how many completions fall between
the client's ready and result signals, excluding warmup and exit.

The tests reject an altered host, missing control, abbreviated pause,
missing client wait and a single-tier record substituted into the
comparison. A uniform offset on every IL reading still passes.
We trust the producer and ordering of the samples. Codex root
independently reproduced the 30 tests and Lean decisions for the
four default processes on 8f357332. No independent live timing.

## Reproduction

Linux x64, .NET SDK 11.0.101, runtime async and server GC, Go 1.27.5,
Lean 4.19.0. Run the [archived](trials.jsonl) checks offline.

```sh
source env.sh
m=bench.csharp.jit_quiet
python -B -m unittest "$m.test_report" bench.csharp.early_tier.test_report bench.csharp.jit_repeat.test_records
python -B -m "$m.report"
```

For the four launches and one separate control, build as in §655 in disposable directories.
Use the archive checks first. The optional rebuilt mode pins against the
local host, libraries and observer because build paths can affect the
digests. It does not reuse the archive's held-handler result for new
artifacts. Verify any new assemblies separately using the §655
controls before attributing an effect to Watch.

```sh
set -e
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
d=$(mktemp -d)
python -B -m bench.csharp.session_tier.build "$d/session"
python -B -m bench.csharp.jit_repeat.build "$d/session" "$d/watch"
python -B -m bench.scale.copy_path.build "$d/driver"
dotnet build bench/csharp/jit_quiet/Hook.csproj -c Release --disable-build-servers --artifacts-path "$d/hook"
observer="$d/hook/bin/Hook/release/Hook.dll"
python tools/netns.py taskset -c 0,1 python -B -m "$m.capture" "$d/watch" "$d/driver/client" "$observer" > "$d/trials.jsonl"
python tools/netns.py taskset -c 0,1 python -B -m "$m.capture" "$d/watch" "$d/driver/client" "$observer" --single > "$d/single.jsonl"
python -B -m "$m.report" "$d/trials.jsonl" --rebuilt "$d/watch" "$observer"
```

Here the namespace launcher failed with EPERM. Exclusive access to
port 18125 was coordinated with the interop port and timing locks.
Matched processes share CPUs 0 and 1. Other builds can consume the
same host quota.
