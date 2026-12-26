# Which side of the stop pipe crossed the deadline?

[Issue #235](https://github.com/davidfowl/wirelab/issues/235) · [Earlier missed stop](../cost/)

## Expected behavior before running

Keep the portable mixed expiry schedule. Start three 16 MiB responses,
resume writers 2 and 3 in order, leave 1 paused. Require both written
reports within the 1,000 ms grace, interruption of 1 and observation of
`stopped TimedOut 0` within 2,000 ms of sending stop. The ordinary
test must also restart successfully. No restart credit after a timeout.

In a disposable .NET 11 build, time the listener result, join of writer
reports, trace dump and stop write separately. Measure reader CPU and
runnable delay around the stop line. A 1,200 ms pause after the dump
should put the write beyond the limit. The same pause after receiving
the line should leave receipt timely but still fail the portable check.
In both cases preserve the actual timeout. Neither control identifies
the cause of the previous missing trace or the original writer mismatch.

Repeat without delays before, during and after concurrent Rattle and
Blood builds. The compilers must make progress during each resumed read.
They provide contention only. This test concerns the .NET adapter.

## Where the clocks sit

[Capture](capture.py) adds markers to a private copy of
[ShutdownProbe.Run](../../../../../../../../library/csharp/ShutdownProbe.cs).
`listener` is the first timestamp after awaiting the listener. It includes
continuation scheduling. `joined` follows all writer reports and the
outcome check. `dumped` includes the worker, lease, decision and writer
trace dumps. `writing` and `printed` surround the original stop
`Console.WriteLine`. Persist these five markers after the write. A kill
during persistence can still leave an incomplete trace. Replay requires
the markers even if the portable test already recorded an error.

After consuming the last writer line, sample the unread byte count
on the unbuffered control pipe. Time the original
[control_line](../../../../../../../../../conformance/shutdown.py) through
receipt, then sample the reader's Linux thread CPU and runnable wait
again just before returning. These counters can span host work and
include observation costs. Time blocked in the pipe is different from
time runnable on a busy CPU. The portable driver measures elapsed time
after this call returns. It checks the paused prefix before raising
the timeout. Keep its verdict and the exact origin from `read_writer`.

Assume one reader, one stop line with a single trailing LF, and the
Linux nanosecond monotonic clock shared by Python and .NET Stopwatch.
The LF must reach the pipe in the interval from write start to the
earlier of write return and receipt. The reader can run before the
writer timestamps its return. [Report.lean](Report.lean) proves both
bounds on the delay from LF delivery until the reader's return marker.
Every value inside is possible given those four markers alone.
[Replay](replay.py) checks Lean against each measured interval.
The [TLC model](model/) explores the separate deadline and join events.
Neither proof predicts OS scheduling or the duration of a dump.

## What the controls distinguish

[Controls](controls.jsonl) share one Release build. Times in milliseconds
start at the portable stop origin. The last column is the interval for
LF delivery to the reader's return marker, rounded to hundredths.

| Pause | Listener | Start writing | Receipt | Portable elapsed | Delay bounds |
| --- | ---: | ---: | ---: | ---: | ---: |
| None | 1,012.49 | 1,025.72 | 1,027.52 | 1,027.7 | 0.32–1.96 |
| Host | 1,011.07 | 2,216.92 | 2,241.62 | 2,243.8 | 3.84–26.87 |
| Reader | 1,015.42 | 1,021.49 | 1,023.69 | 2,242.2 | 1,217.90–1,219.90 |

The two failed observations differ by only 1.6 ms. In the host case
the write had yet to begin at the deadline. In the reader case the
complete line had already arrived nearly a second before the limit.
Both stopped without restart. The unforced control passed and restarted.

Reviewer native_build [repeated all three controls](review.jsonl) from
a separate archive at [05c77c70](https://github.com/davidfowl/wirelab/commit/05c77c70)
on the same host. The reviewer checked the assembly hashes and reused
the binaries. The ordinary stop passed at 1,041.1 ms. The delayed host
began writing at 2,449.7 ms. The delayed reader received the line at
1,059.4 ms and reported a 2,259.8 ms timeout. The reviewer also replayed
the compiler episode. That episode has no independent live repeat.

## What happened without forced delays?

[All eight stops](native.jsonl) passed and restarted. Both compiler
processes advanced during every resumed read. Times below are in ms.
Reader wait sums runnable time over the two resumed body reads alone.
The stop read has its own separate counters. The dump span covers
the four original trace dumps, including any scheduling inside them.

| Builds | Reader CPU index | Written 3 observed | Reader wait | Listener | Dump span | Portable stop |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Before | 0 | 86.28 | 0.02 | 1,148.00 | 55.32 | 1,249.3 |
| Before | 1 | 105.27 | 0.05 | 1,015.11 | 5.19 | 1,023.7 |
| During | 0 | 504.99 | 118.70 | 1,262.77 | 5.47 | 1,271.9 |
| During | 1 | 785.28 | 0.20 | 1,193.39 | 59.32 | 1,255.8 |
| During | 1 | 185.23 | 0.07 | 1,065.00 | 29.74 | 1,106.7 |
| During | 0 | 651.14 | 575.89 | 1,015.10 | 5.46 | 1,036.2 |
| After | 1 | 85.98 | 0.02 | 1,569.48 | 29.04 | 1,610.9 |
| After | 0 | 79.65 | 0.01 | 1,016.32 | 5.02 | 1,025.1 |

The **slowest stop followed both builds**. The deadline callback ran
at 1,036.2 ms. The paused writer's transport await exited at 1,412.5 ms
and its interruption was observed at 1,471.7 ms. The listener result
marker followed at 1,569.5 ms. At most 8.0 ms elapsed from delivery of
the stop LF to the reader's return marker. The observations cannot
separate runtime pauses from scheduling or attribute the earlier miss.

In the last stop under contention the reader spent 575.9 ms runnable
during body reads and 11.7 ms runnable during the stop read. It still
observed both written reports within 652 ms. Preserve the earlier
writer 2 mismatch and the 2,787.8 ms stop without a worker dump.
Next capture the paused writer's path from cancellation through
transport completion and slot return. Keep the original suite verdict.

## What replay rejects

Reviewer native_build changed the controls at 05c77c70 to use one
CPU for both processes, moved the listener result ahead of the paused
transport, and charged the client more CPU plus wait than the whole
episode. All three edits passed. The [regressions](test_report.py)
now reject them. [RunSlots](../../../../../../../../../src/csharp/Server.cs)
joins each slot and [ProduceAsync](../../../../../../../../../src/csharp/HttpResponseBody.cs)
drains a pending write before returning. A listener result cannot
precede those transport and disposal markers. Changing a credible
receipt by one nanosecond can still pass. No bound authenticates a trace.

## Reproduce

Use Linux x86-64, SDK 11.0.101, .NET 11.0.1 and Lean 4.19.0. Follow
the [native preparation](../../README.md#reproduce) for a fresh `work` directory.
Only the compiler workload uses the pinned 180276ac inputs. Rattle
3237c149 built the library theorem and Blood v0.0.19 built checks.
Both exited zero with the same output digests as the previous episode.
The .NET copy comes from 3ef4c97a with the capture at 05c77c70.
Namespace creation was denied here. We ran each command serially on
ephemeral loopback ports. Use the pinned TLC jar in `TLC_JAR`.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
p=tests.server.shutdown.mixed_clock.decision.affinity.completion.runtime.stop
r=tests/server/shutdown/mixed_clock/decision/affinity/completion/runtime/stop
python -B -m unittest "$p.test_report"
python -B -m "$p.model.check"
python -B -m "$p.replay" "$r/controls.jsonl" --controls
python -B -m "$p.replay" "$r/review.jsonl" --controls
python -B -m "$p.replay" "$r/native.jsonl"
python tools/netns.py python -B -m "$p.capture" "$work" > "$work/controls.jsonl"
app="$work/probe/tests/library/csharp/bin/Release/net11.0/Checks.dll"
python tools/netns.py python -B -m "$p.capture" "$work" --app "$app" --native > "$work/native.jsonl"
```

Keep the native exit status even when replay succeeds. The controls
write the portable failures to the archive. Use control replay to
require the intended ordering and deadlines.
