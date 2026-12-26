# Can the client finish before the application's write task?

**Yes.** Twice the client read all 16 MiB of reply 2, saw EOF and received
`interrupted 3` while the public write task for reply 2 was still pending.
That task later completed successfully. A reviewer repeated the experiment
on a fresh build. All three observations used an intentional pause in a
test copy of the .NET 11 server.

This matters for [#235](https://github.com/davidfowl/wirelab/issues/235).
The original run got the same unexpected line. We cannot infer the result
of write 2 from that line, the payload, EOF or even a pending task at the
shutdown callback. Keep the failure and wait for the writer's own result.

## What can be observed?

The [adapter](../../../../library/csharp/ShutdownProbe.cs) starts three
16 MiB writes. Reader 1 stays paused. The observer requests shutdown,
reads reply 2 through EOF and expects `written 2` before resuming reader 3.
The [portable schedule](../../../../../conformance/shutdown.py#L516-L530)
gives both resumed replies and reports one second together. We kept that
limit and the extra second for stop.

[SendAsync](../../../../../src/csharp/HttpResponseBody.cs) checks the
write deadline after the socket await. Its finally block releases the
buffer by clearing `busy` and waking any waiting worker. Shutdown can
cancel the producer wait. Once the buffer is free the worker can close
the socket while the public write task still has work to do.

The [instrumented copy](capture.py) brackets the real final check.
[Decision.cs](Decision.cs) samples `WriteAsync(...).AsTask().Status`
during the grace callback. A callback is one observation of shutdown.
It cannot date when cancellation reached each linked token.

| Pause in the copy | Task at callback | Last check | Final task | First writer report |
| --- | --- | --- | --- | --- |
| None | Succeeded | Passed | Succeeded | written 2 |
| Before check, until token cancellation and sample | Pending | Failed | Cancelled | interrupted 3 |
| After check, until sample | Pending | Passed | Succeeded | interrupted 3 |
| After success, delay the report only | Succeeded | Passed | Succeeded | interrupted 3 |
| After buffer release, until client acknowledgement | Pending | Passed | Succeeded | interrupted 3 |

These are [two observed blocks](controls.jsonl), one in reverse order.
Both ordinary stops passed. The other eight deliberately failed the
portable schedule. In those controls the probe orders reports 1 and 2
after report 3. That lets us vary the write result while keeping the
first line identical. The [bounded TLA+ model](model/) also permits
successful publication after EOF without the last pause. It assumes
eventual progress and excludes other causes of write failure.

### How do we know the task was still pending?

In the last control, the probe delays returning from `SendAsync` after
it releases the buffer lock. The client creates a file only after
reading the entire first control line following EOF. The writer samples
its own public task after observing that file and before returning.
Thus the ordering follows from communication between processes.
The table shows ms after the stop signal marker.

| Trace | Check passed | After release | Client EOF | First line read | Task still pending | Success observed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [5](controls.jsonl#L5) | 71.2 | 88.8 | 1,046.6 | 1,047.1 | 1,053.3 | 1,053.3 |
| [6](controls.jsonl#L6) | 61.7 | 65.2 | 1,024.2 | 1,033.0 | 1,034.7 | 1,034.7 |

The last two columns round to the same tenth of a millisecond. The
recorded order and the acknowledgement distinguish them. Reviewer
`async_inspect_review` rebuilt 1ac33da5 in a separate archive. The task
was still pending 30.9 ms after EOF in the independent run. Six changes
contradicting the observation failed replay. These experiments demonstrate
a possible order. They cannot estimate its frequency in ordinary traffic.

## Did the original failure recur during compilation?

**No.** Three of [four unforced stops](native.jsonl) passed. In
[stop 3](native.jsonl#L3), writer 2 passed the last check at 586.9 ms,
the application observed success at 615.2 ms and the client received
`written 2` at 725.5 ms. All times here start at the portable stop origin.

Reader 3 resumed at 725.5 ms. The grace callback ran at 1,031.8 ms.
The continuation for transport 3 reported successful transport and
observed cancellation at 1,126.2 ms. The application reported interruption.
The client had all 16 MiB and saw EOF at 1,149.9 ms. It then saw
`interrupted 1` instead of `written 3`. Client runnable wait during read 3
was 207.5 ms. The final check instrumentation applies only to writer 2.
Do not attribute writer 3's result to a specific instruction.

Both compiler CPU counters advanced around all eight resumed reads.
The four stops share one build interval. The instrumentation, scheduling,
runtime and host load can affect timing. The original failure involved
writer 2 and an unknown compilation stage. The new failure remains a
qualification miss in its own right.

## Reproduce

From the repository root with the pinned tools and TLC jar, replay the
archives and require the six model counterexamples.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
p=tests.server.shutdown.mixed_clock.decision
d=tests/server/shutdown/mixed_clock/decision
python -B -m unittest "$p.test_replay"
python -B -m "$p.replay"
python -B -m "$p.replay" --native 4 "$d/native.jsonl"
python -B -m "$p.model.check"
```

For a fresh probe, build from this checkout. The application and listener
sources stay untouched. Only the temporary copy receives the timestamps
and gates.

```sh
work=$(mktemp -d)
app=$(python -B -c 'from tests.server.shutdown.mixed_clock.decision.capture import *
import sys
print(build(Path(sys.argv[1]), instrument_copy=instrument_copy))' "$work/probe")
python -B -m "$p.capture" "$app" --blocks 2 >"$work/controls.jsonl"
python -B -m "$p.replay" "$work/controls.jsonl"
```

For compiler overlap use a separate source tree at 71946b0d. Follow
[the native build procedure](../BUILD-LOAD.md#recorded-builds) using the
audited `//:http11` action. Set `tree` to the disposable checkout root.
In its `src/rattle` prepare the native dependencies, interface, bodies
and contracts in the execution root layout. The driver audits the graph
and runs the RattleTheorem command with its action environment directly
so its process CPU ticks are visible. It also builds Blood checks.
Preserve both process output and verdicts.

```sh
python -B - "$tree" >"$work/graph.json" <<'PYTHON'
import json, runpy, sys
from pathlib import Path
plan = runpy.run_path("evidence/check-rattle-plan.py")
json.dump(plan["query"](Path(sys.argv[1]) / "src/rattle"), sys.stdout)
PYTHON
status=0
python -B -m "$p.native" "$app" "$tree" "$work/graph.json" \
  >"$work/native.jsonl" 2>"$work/build.log" || status=$?
echo "$status" >"$work/native.status"
python -B -m "$p.replay" --native 4 "$work/native.jsonl"
```

The initial capture checked the builds' exit codes and saved the failed
stop in JSON. The current driver also returns nonzero on a failed stop.
Replay validates the observations and can succeed on a failure archive.

Linux x86-64, four CPUs of quota, .NET SDK 11.0.101 and runtime 11.0.1,
Blood 0.0.19, native Rattle 3237c149. Both compiler actions exited zero.
The Rattle action used cached dependencies and a fresh theorem. We did
not run the native publish and verdict stages or qualify the whole server.

| Artifact | SHA-256 |
| --- | --- |
| Checks.dll | `db09a613077a68cdfedb1a7ebbff72b7060771672342d6961cac6dcb0e2b7639` |
| Http11.dll | `cc0364047ecb79808ed4941e1270e09acbb54414f8a3ba93c29adc3b910eaceb` |
| Blood checks | `ba42c9a632f40dc0709c02eb91cb66db07fee16847e903c9c1fe96937542eddd` |
| Rattle http11.theorem | `aeace193a79de6deee876789fbe1045a6f63da44fb823a40c6b75284a997fc4f` |
