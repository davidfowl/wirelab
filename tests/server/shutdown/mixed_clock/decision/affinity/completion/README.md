# When does the producer give up its response buffer?

[Issue #235](https://github.com/davidfowl/wirelab/issues/235) · [Previous report snapshots](../)

Keep the local mixed-expiry policy. Readers 2 and 3 must finish in
order within one shared second, including the original EOF and report
checks. Keep reader 1 paused and the separate stop allowance. Preserve
the portable verdict, restart check and both compiler progress checks.

A successful [SendAsync](../../../../../../../src/csharp/HttpResponseBody.cs#L124-L207)
returns from the socket helper before resetting the buffer. The writer
must clear busy under the lock before its public task can complete.
[ProduceAsync](../../../../../../../src/csharp/HttpResponseBody.cs#L253-L283)
must wait for the lease before disposing the buffer. It can observe
cancellation while the write is pending. Check whether the long gaps
after the last deadline check precede reset, span the end of the lease,
or follow it. Try to observe both task states at disposal. Do not infer
a task outcome from the client's EOF or the disposal alone.

## What the timestamps mean

A successful 16 MiB write has two different calls to `Dispose`.

1. [Reset](../../../../../../../src/csharp/ResponseBuffer.cs#L114-L126)
   calls `Dispose` because this array exceeds the line buffer limit.
   Returning it to the shared pool with clearing enabled happens **inside**
   the reset bracket, before the writer locks the gate and clears `busy`.
   An exception on the write path skips reset.
2. The producer normally waits for the application report. Cancellation
   can end that wait while the writer is still active. The producer
   invalidates the writer, waits for any outstanding buffer lease and
   calls `Dispose` in its own cleanup. On success the buffer is already
   empty. The new status read is just before this second call.

[The test copy](capture.py) marks the instant before clearing `busy`
under the writer lock. It reads the public task status just outside that
lock before returning from the writer. It separately brackets producer
cleanup around the status read and the final dispose call. All timestamps
are taken in the server. They include scheduling, runtime work and
probe costs. The reset bracket cannot isolate the CPU cost of clearing.

[Publication.lean](Publication.lean) bounds one transition from pending
to terminal. A pending sample raises the lower bound to the **start**
of its interval. A terminal sample lowers the upper bound to the **end**.
The initial bounds are the end of the writer's own sample inside
`SendAsync` and the adapter's first report observation. For the forced
lease control the writer is also held through the acknowledgement.
[Replay](replay.py) checks the callback and producer samples against
the joined outcome and compares the endpoints with Lean on each writer.
Assume a monotone task, a common clock and one status read per bracket.
Equal ticks are allowed. This does not verify the runtime or locate
the instant when it makes a continuation runnable.

The [TLC model](model/) checks the order across writer and producer.
A waiting producer can resume on another thread as soon as the writer
signals the drain, even before the writer leaves its lock. Replay
therefore requires the pre-clear marker before cleanup. It deliberately
leaves the outside-lock marker unordered with cleanup. Skipping the
drain in the model violates the lease rule. The tests reject an early
clear, a reset on the failed path, impossible status samples and the
wrong collector. Shifting a reset mark one tick inside its legal
interval still passes.

## How long did completion take?

The [first run](native.jsonl) and [independent repeat](review.jsonl)
each passed two stops before compilation, four during and two after,
including restart. Both compiler counters advanced around all 16
loaded reads across the two runs. Each run switched the endpoint that
shared CPU 0 with the compilers. In all 32 resumed writes the task was
pending at the sample after unlocking and successful at producer cleanup.
The pipe held ten bytes at every report sample.

The slowest interval from the final deadline check to the application
observing success was on writer 2 in stop 4 each time. The server shared
the compiler CPU in that stop. Times below are elapsed milliseconds.
The last column gives client runnable wait during that body read, which
can overlap server activity.

| Run and stop | Total | To reset | Inside reset | Reset end to outside lock | Outside to adapter | Client wait |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [First 4](native.jsonl#L4) | 80.716 | 0.328 | 78.478 | 0.098 | 1.813 | 0.000 |
| [First 5](native.jsonl#L5) | 57.292 | 53.753 | 1.366 | 0.042 | 2.130 | 0.092 |
| [Repeat 4](review.jsonl#L4) | 13.658 | 0.523 | 11.039 | 0.417 | 1.680 | 15.092 |

The largest gap after the outside marker was 4.449 ms. The longest
client runnable waits were 82.867 and 57.295 ms. The earlier
[679.4 and 184.6 ms gaps after compilation](../) did not recur.
This probe at [2b67857d](https://github.com/davidfowl/wirelab/tree/2b67857d)
copied the current Directory.Build.props into the temporary project,
checked server GC in the runtime config and recorded it in each process.
The earlier temporary projects omitted that file. The changed probe,
build and scheduling prevent attributing the difference to GC.

In the [forced controls](controls.jsonl), the baseline passed.
All four holds produced the original unexpected line. Writer 2 failed
the forced deadline check but succeeded in the three other holds.
In the [lease hold](controls.jsonl#L5) the producer saw a pending task
before disposal. The reader then saw EOF and the mismatch while the
task was still pending. The adapter observed success 1,179.696 ms
after the outside marker. The acknowledgement narrowed the possible
publication interval to 0.048 ms. These controls show why the order
failure alone cannot identify the writer's outcome.

The ordinary Release projects also passed the .NET 11 server profiles
on CPUs 2 and 3 during the repeat's compiler interval, including all
24 shutdown checks. We did not track compiler overlap for individual
portable profiles. The original failure under build load remains
unexplained. Next measure thread CPU and runnable wait across reset
and its preceding continuation on the same worker when possible.

## Reproduce

Run from the repository root with Lean 4.19, Python 3.12, the pinned
TLC jar and .NET SDK 11.0.101 (runtime 11.0.1). Replay checks consistency
even for a failed stop. Keep the capture exit status separately.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
m=tests.server.shutdown.mixed_clock.decision.affinity.completion
d=tests/server/shutdown/mixed_clock/decision/affinity/completion
python -B -m unittest "$m.test_replay"
python -B -m "$m.model.check"
python -B -m "$m.replay" --controls "$d/controls.jsonl"
python -B -m "$m.replay" "$d/native.jsonl"
python -B -m "$m.replay" "$d/review.jsonl"
```

For new observations, use Linux with two available CPUs. The recorded
host allowed four CPUs of quota. Each capture builds its own disposable
probe. The adapter must obtain a pending task on each paused write before
it resumes. A synchronous write is outside this diagnostic's scope.
The host denied network namespaces here. We used exclusive ephemeral
loopback ports in the [documented fallback](../../../../../../../CONTRIBUTING.md#server-checks-before-pushing).

```sh
work=$(mktemp -d)
python -B tools/netns.py python -B -m "$m.capture" "$work" >"$work/controls.jsonl"
python -B -m "$m.replay" --controls "$work/controls.jsonl"
```

Use a **fresh** work directory for each native run. Follow the
[parent procedure](../../#reproduce) with `tree=$work/tree` at
[180276ac](https://github.com/davidfowl/wirelab/tree/180276ac)
and the audited graph in `$work/graph.json`. Use this driver in
place of the parent driver.

```sh
status=0
python -B tools/netns.py python -B -m "$m.capture" "$work" --native \
  >"$work/native.jsonl" 2>"$work/native.log" || status=$?
echo "$status" >"$work/native.status"
python -B -m "$m.replay" "$work/native.jsonl"
```

The compiler load was Blood 0.0.19 building the library checks and
native Rattle 3237c149 building the library theorem with fresh interface,
bodies and contracts and cached dependencies. Neither exercise qualifies
those servers. We skipped the Rattle publication and verdict stages.
The archive's last line identifies the probe binaries and compiler
outputs by SHA-256.
