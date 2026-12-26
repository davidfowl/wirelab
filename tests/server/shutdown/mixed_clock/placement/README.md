# Whose CPU did the shutdown need?

The [mixed stop](../../../../../conformance/shutdown.py#L516-L530) pauses
three 16 MiB replies. The client sends stop, reads reply 2 through EOF,
checks the writer's report, then does the same for reply 3. Reply 1 stays
paused. The two resumed replies and their reports share **one second**.
A slow client can leave writer 3 blocked even when the server has a CPU
available. A slow server can leave an available client waiting for data.

We kept the same .NET 11 probe and moved the compilers. Sharing either
endpoint's CPU gave five passing stops out of eight, for different reasons.

| Compiler placement | Passed | Other outcomes | Client queued on read 2 | Host starts arming timer | Client sees EOF 2 | Client resumes 3 |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| [No loops](trials.jsonl) | 8/8 | | 0.0 | 5.3 | 45.8 | 46.3 |
| [Client CPU](trials.jsonl) | 5/8 | 2 late, 1 inconclusive | 363.8 | 5.6 | 407.0 | 424.8 |
| [Server CPU](trials.jsonl) | 5/8 | 2 report mismatches, 1 partial body | 0.0 | 151.9 | 556.0 | 557.4 |
| [Third CPU](separate.jsonl) | 16/16 | Command status unresolved | 0.0 | 5.8 | 62.7 | 64.4 |
| [Third CPU, independent repeat](review.jsonl) | 16/16 | | 0.0 | 5.7 | 73.5 | 75.2 |

All times are medians in ms. Queued time is the client thread's runnable
wait around read 2. The other columns start at the portable stop origin.
The client CPU arm time has seven samples. [One observer](trials.jsonl#L10)
resumed 16 ms past the deadline and lost the host trace. Both client
samples remain. Each third-CPU series also passed eight unloaded controls.

## Why a complete reply can still fail

* [Server contention, trial 15](trials.jsonl#L15). The transport
  continuation for writer 2 ran at 289.4 ms. The application observed
  success at 1,060.1 ms. By the time the client resumed reader 3 at
  1,133.2 ms on the trace clock, the portable second was gone. It still
  got all 16 MiB. The cancellation callback ran at 1,209.4 ms, before
  the continuation for transport 3 at 1,374.0 ms. Transport 3 succeeded
  and observed cancellation. The application reported interruption.
  The first unexpected report was `interrupted 1` instead of `written 3`.
  [Trial 4](trials.jsonl#L4) also delivered the full body with the same
  mismatch. [Trial 18](trials.jsonl#L18) delivered only 4,046,848 bytes.
* [Client contention, trial 16](trials.jsonl#L16). Writer 3 reported
  success by 949.8 ms. The client saw EOF at 1,132.9 ms and received
  the report at 1,133.9 ms. Both endpoints can tell the truth and the
  portable schedule still fails.

These timestamps locate observations. They cannot date kernel completion
or the instant a token changed. None of these runs reproduced the
[original mismatch](https://github.com/davidfowl/wirelab/issues/235)
while waiting for writer 2. The [TLC model](../model/) still admits
opposite writer results after the same first line. Preserve the original
failure. Use separate CPUs for timed qualification, keep contended
runs as additional checks and retain both endpoints' clocks.

## What does the proof cover?

[Lean](Isolation.lean) assumes an ordered trace and a queue charge that
fits within its observation interval. In the recorded complete traces
the boundaries are the read 2 wrapper entry, the two scheduler samples,
receipt of the first writer report, read 3 wrapper entry and EOF 3.
[Replay](replay.py) checks these inequalities. A timely read 3 can
consume at most the remainder of the shared second. Two example schedules
also show why subtracting the client's queue time cannot recover server CPU.
The endpoints run in parallel. The proof assumes the measurements and
does not verify the scheduler or the binary.

Linux reports thread counters just before each timestamp. In
[one isolated trial](separate.jsonl#L8) the read 3 CPU delta exceeded
the timestamp difference by 1.396 ms. We retain the raw counters and
make no per-read CPU attribution. Reviewer `async_inspect_review` added
ten seconds to the final client CPU reading at b90d6aa5 and replay still
accepted it. A [regression](test_replay.py) now rejects CPU plus queue
charges larger than the entire surrounding trial. Smaller errors can pass.

## How to repeat the experiment

Linux x86-64, four CPUs of quota, SDK 11.0.101, runtime 11.0.1, Blood
0.0.19 and rustc 1.100.1. The [diagnostic](../probe.py) adds clocks
to disposable copies of the library and adapter at f2d5b2a2. The first
two series used Checks.dll SHA-256
`4d80d483738a363d2003eda15648f66808433d53b0fa100084c2a8984e49a328`
and Http11.dll SHA-256
`d4d8f3120eff2ec26b09f1a89a5eb3d68742e08260b4849ea9c3a6cbd0db4801`.

[Capture](capture.py) pins the reader and host to separate logical CPUs,
checking the reader and host main thread at the third pause. Eight Blood
and eight rustc loops inherit a CPU mask. They supply competing work.
They do not reproduce the original native Rattle build. Both compiler
families made progress in every loaded trial. Child CPU ticks span the
trial including startup. We do not sample compiler affinity or establish
continuous activity during a read. A consistent relabeling of the third
CPU can pass replay.

Each block uses four pairs and reverses client placement within alternate
pairs. The second block mirrors the loaded CPU. With `--separate` the
same loops use a third CPU in both blocks. Two controls precede and follow
each block. Trials in a block share compilers. The series ran sequentially
on a shared host, so the comparison cannot attribute every difference
to CPU placement.

The first separate run recorded 24 passing verdicts, but its outer command
returned nonzero without a diagnostic. That discrepancy is unresolved.
The reviewer rebuilt from b90d6aa5 in a separate archive. Capture and
replay both exited zero. The adapter hash differed. This repeat checks
behavior, not build reproducibility. Even the [slowest unloaded control](review.jsonl#L12)
saw EOF 2 at 817.3 ms.

Run from the repository root. Replay can succeed on an archive containing
failed stops. Capture returns nonzero for any failed or inconclusive stop.
Keep stdout, stderr and process status for each run.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
d=tests/server/shutdown/mixed_clock/placement
p=tests.server.shutdown.mixed_clock.placement
python -B -m unittest "$p.test_replay"
lean -DwarningAsError=true "$d/Isolation.lean"
python -B -m tests.server.shutdown.mixed_clock.model.check
python -B -m "$p.replay"
python -B -m "$p.replay" --separate "$d/separate.jsonl"
python -B -m "$p.replay" --separate "$d/review.jsonl"
```

Fresh captures require three available logical CPUs, taskset and space
for 16 compiler work directories. Use one probe for both series.

```sh
work=$(mktemp -d)
probe=$(python -B -c 'from pathlib import Path
from tests.server.shutdown.mixed_clock.probe import build
import sys
print(build(Path(sys.argv[1])))' "$work/probe")
for mode in shared separate; do
  options=()
  if [ "$mode" = separate ]; then options=(--separate); fi
  status=0
  python -B -m "$p.capture" --probe "$probe" "${options[@]}" \
    >"$work/$mode.jsonl" 2>"$work/$mode.log" || status=$?
  echo "$status" >"$work/$mode.status"
  python -B -m "$p.replay" "${options[@]}" "$work/$mode.jsonl"
done
```
