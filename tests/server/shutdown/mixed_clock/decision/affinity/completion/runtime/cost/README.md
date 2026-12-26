# What does observing the worker cost?

[Shutdown #235](https://github.com/davidfowl/wirelab/issues/235) · [Clock assumptions and earlier misses](../)

Keep the same instrumented .NET 11 adapter and library in both modes.
Check all three points for each executing writer. Compare time inside
each probe, the synchronous reset, and the client's runnable delay on
the two resumed reads. Preserve the one-second deadline, restart and
the compiler-progress check for each read. Missing scheduler charges
must stay unknown.

## Which observation failed?

The [scheduler series](both.jsonl) passed eight stops. The
[CPU-only series](cpu.jsonl) passed seven. In stop four the server
shared CPU 0 with both compilers and the reader ran on CPU 1. Both
compilers advanced by two ticks over each resumed read. Relative to
the portable stop origin, the reader recorded EOF at 94.8 and 150.1
ms. It saw the matching written reports by 95.3 and 150.7 ms. The
two reads included 0.706 ms of client runnable wait in total.
**The stop took 2,787.8 ms against 2,000 ms.** The capture exited 1.
There was no restart. This is a different outcome from waiting for
written 2 and seeing interrupted 3.

The older [capture](https://github.com/davidfowl/wirelab/blob/b7945c6b/tests/server/shutdown/mixed_clock/capture.py)
rethrew the elapsed-stop timeout before reading any worker dump.
The portable reader and pipe samples survived. There are no worker
clocks for this failure. We cannot tell when the server finished,
when the stop line became readable or why it was observed late.
The CPU-only series fails full replay. [Cost replay](../cost.py)
reports zero samples for that stop and exits 1. It checks surviving
thread-clock bounds and per-read compiler progress separately.
No timing comparison here assigns a zero cost to a missing trace.

Among the seven stops with both sets of samples, median elapsed time
per probe fell in every pair, from 123–331 µs to 4–10 µs rounded to
the nearest microsecond. Each median covers three points on each of
two writers. The largest single probe increased from 12.318 to
24.197 ms. CPU-only stop three passed despite 290.843 ms in writer
3's reset and 161.943 ms of client runnable delay across both reads.
Those clocks can overlap. Neither series isolates the effect on stop
latency. The scheduler series ran first. Other work shared this host.

### Can the observer alone miss the deadline?

[The control](../late.py) waits 1.2 seconds **after** reading the
correct stop line, before returning it to the portable test. The same
assembly with the old capture failed at 2,224.4 ms and produced zero
JSON records. [The revised capture](../../../../../capture.py)
keeps complete dumps after this specific timeout. An incomplete dump
still raises the original failure. In the [new record](late.jsonl)
the observer had the line by 1,067.7 ms and returned it after
2,267.8 ms. The portable verdict still fails. This controlled result
does not explain the earlier unforced miss.

Reviewer handoff_model [repeated the control](late-review.jsonl) at
[4a9ee549](https://github.com/davidfowl/wirelab/commit/4a9ee549) in
a separate archive with the same assemblies. The stop line arrived
by 1,147.1 ms. The recorded 2,347.4 ms timeout retained all six worker
samples and all three writer records. Both controls kept the failure
without restart credit.

## A failure in the CPU-only control

Both [full](both-controls.jsonl) and [CPU-only](cpu-controls.jsonl)
controls produced the four expected report order failures. The
full series separated sleep and spin. **CPU-only replay exited 1.**
With a 20 ms sleep before resetting the buffer, writer 2 spent 53.413
ms in the combined interval and used 33.304–33.386 ms of thread CPU.
With 20 ms of deliberate CPU the corresponding figures were 22.509
and 22.415–22.498 ms. These intervals are narrow. They measure the
delay and real reset together. The observation cannot assign the CPU
to the sleep, the array clear or runtime work. Keep the 20 ms check.
The [isolated repeat](alone.jsonl) on the same assembly
passed with sleep at 4.632–4.691 ms CPU and spin at 22.827–22.831 ms.
A future control should bracket the delay itself as well.

Reviewer handoff_model reproduced the 21 earlier tests in a separate
archive at [b7945c6b](https://github.com/davidfowl/wirelab/commit/b7945c6b).
Full replay rejected a mixed series. The helper used after a missing
compiler tick still accepted one. The reviewer also removed the narrow
brackets from a tagged record. Both edits now fail. Untagged earlier
archives retain their original clock semantics.

## Reproduce

The ordinary diagnostic episodes used [b7945c6b](https://github.com/davidfowl/wirelab/commit/b7945c6b)
on Linux x86-64, SDK 11.0.101 and .NET 11.0.1. Both compilers finished
successfully in each episode with matching output hashes. Only the
Blood checks and Rattle theorem supplied load. Network namespaces
were denied here. Tests used exclusive ephemeral loopback ports.

Use the [native preparation instructions](../../#reproduce) twice
for independent fresh compiler outputs. Let `a` and `b` name those
work directories and `out` a separate empty directory. The pinned
180276ac Rattle and Blood inputs supply build load only. Each stop
starts a fresh server. Use the same .NET assemblies throughout.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
p=tests.server.shutdown.mixed_clock.decision.affinity.completion.runtime
r=tests/server/shutdown/mixed_clock/decision/affinity/completion/runtime
python tools/netns.py python -B -m "$p.capture" "$out" > "$out/both-controls.jsonl"
app="$out/probe/tests/library/csharp/bin/Release/net11.0/Checks.dll"
python tools/netns.py python -B -m "$p.capture" "$out" --app "$app" --cpu-only > "$out/cpu-controls.jsonl"
python tools/netns.py python -B -m "$p.capture" "$a" --app "$app" --native > "$out/both.jsonl"
python tools/netns.py python -B -m "$p.capture" "$b" --app "$app" --native --cpu-only > "$out/cpu.jsonl"
python tools/netns.py python -B -m "$p.late" "$app"
python -B -m "$p.cost" "$out/both.jsonl" "$out/cpu.jsonl"
python -B -m "$p.replay" "$r/cost/both-controls.jsonl" --controls
# Expected failure of the archived CPU separation check
python -B -m "$p.replay" "$r/cost/cpu-controls.jsonl" --controls
```
