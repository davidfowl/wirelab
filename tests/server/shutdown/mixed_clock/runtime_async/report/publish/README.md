# Did the listener finish before the stop line was late?

[Issue #235](https://github.com/davidfowl/wirelab/issues/235) · [Previous comparison](../)

## Expected behavior before capture

Keep the [mixed shutdown schedule](../../../../../../../conformance/shutdown.py).
Pause three 16 MiB responses. Resume 2 then 3 and require complete
bodies, EOF and matching reports during the same 1,000 ms grace. Leave
writer 1 paused until interruption. Require stop within the original
2,000 ms total allowance and a successful restart. Preserve every
portable failure, including a complete body with the wrong report.

Run the same [paired compiler plan](../capture.py) on the ordinary and
traced .NET 11 adapters. Reuse the original body and report sampling.
Measure listener return, report join, diagnostic output and stop
publication in the same process. Include the stop read during failure
recovery without resuming any additional peer. Check each rounded
recovery timestamp against the underlying line reads. Distinguish
a delayed reader from delayed host publication with separate controls.
The earlier writer controls must still give the same first unexpected
line after opposite final checks. No timing allowances change.

## What the same stop shows

**All 16 [unforced stops](pair.jsonl) passed the portable schedule.
The stricter timer replay failed.** On 561e1983, stop 2 before the
compilers started recorded a cancellation callback 995.243866 ms after
arming began. The [existing check](../../../CONTENTION.md#is-the-timer-early)
allows one 4 ms tick on the 1,000 ms grace. The observation was
0.756134 ms earlier than the 996 ms lower bound. The paused transport
reported cancellation after 995.883923 ms. Both resumed writers had
already reported success. Stop was observed at 1,057.2 ms and restart
passed. A callback is distinct from individual token delivery. The
record does not explain the early callback or the original writer race.

In a [fresh repeat](alone.jsonl) of placement 2 on the same binaries
with the other builds stopped, the callback arrived 1,048.556382 ms
after arming. Stop was observed at 1,394.8 ms and restart passed.
The repeat passes the stricter check. It cannot replace the failure.

The other 15 stops passed individual replay, including all eight
under compiler load. Each compiler advanced during all 16
loaded reads. Both returned zero. Each of the eight ordinary and
eight diagnostic processes restarted. The [previous run](../) still
fails at stops 10 and 11. No trial here reproduced the original
writer 2 mismatch without a forced ordering. Keep #235 open.

The table shows the four **traced** stops during compilation. All
times are milliseconds. Listener and received use the portable stop
origin. Join and dump are successive durations. The last column
bounds the interval from the stop LF entering the pipe to the
instrumented read returning. A read can precede the return from
Console.WriteLine.

| Stop | Shared CPU 0 | Listener | Join | Dump | Received | LF to return |
|---|---|---:|---:|---:|---:|---:|
| 6 | Client | 1020.17 | 1.78 | 4.96 | 1034.96 | 3.99–8.11 |
| 7 | Server | 1221.55 | 23.72 | 25.79 | 1274.08 | 0.81–3.69 |
| 10 | Server | 1141.85 | 56.89 | 2.76 | 1250.33 | 2.43–49.02 |
| 11 | Client | 1017.33 | 1.21 | 4.90 | 1027.28 | 0.31–3.99 |

On stop 6 the reader found all 19 stop bytes waiting. At stop 11,
reader 2 spent 14.89 ms executing and 207.48 ms runnable but waiting.
Reader 3 spent 19.22 and 250.69 ms respectively. Those counts describe
the client during each body read. They cannot locate the last second of
the previous run. The stop counters use the same whole-trial bound as
the [earlier diagnostic](../../../decision/affinity/completion/runtime/stop/).
A synthetic 500 ms client charge inside a 36 ms read bracket still
passes that coarse check. Avoid attributing short intervals with it.

## How to distinguish failures

[Forward controls](controls.jsonl) and [reverse controls](review.jsonl)
used the same binaries. Reviewer shutdown_review independently ran
the reverse sequence from a separate archive of 4200a4bd.

* A 1,200 ms host delay moved publication past the limit. With the same
  delay on the reader, the LF was received within the limit. Both failed
  the portable stop check. In reverse order the host began printing at
  2,350.34 ms. The delayed reader received at 1,123.62 ms and returned
  at 2,324.07 ms.
* In each order, delaying the final check and delaying only the report
  both gave a complete second body and `interrupted 3` first. The task
  was cancelled in the former case and succeeded in the latter.
* [Replay](replay.py) now bounds each rounded recovery timestamp between
  the corresponding line read and the next read or trial end. The
  [tests](test_publish.py) reject a 999,999 ms final time, a callback
  sample after diagnostic output and a 43rd pending byte after three
  14-byte reports when the stop sample is empty. The prior check
  accepted the impossible time and byte count.

The disposable host maps five monotonic timestamps before admission.
It records them after the listener await, after joining application
reports, after both dumps and around the stop write. A missing marker
invalidates the trace. These markers include continuation scheduling.
They cannot date the instant a task first became ready.

[Prefix.lean](Prefix.lean) bounds the stop bytes that survive earlier
samples assuming FIFO order, a single reader that consumes exactly
through each LF and no intervening read of the stop line. Replay
checks the inequality on the measured counts and applies the earlier
[stop bounds](../../../decision/affinity/completion/runtime/stop/Report.lean).
The bounded [writer](../model/) and
[stop](../../../decision/affinity/completion/runtime/stop/model/) models
check order separately. Neither model proves the runtime meets a deadline.

## Reproduce

Use Linux x86-64, .NET SDK 11.0.101, runtime 11.0.1 with server GC,
Lean 4.19.0 and the pinned TLC jar. Replay from the repository root.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
m=tests.server.shutdown.mixed_clock
p=$m.runtime_async.report
python -B -m unittest "$p.publish.test_publish" "$p.test_report"
python -B -m "$p.publish.replay"  # archived early callback, expected status 1
python -B -m "$p.model.check"
python -B -m "$m.decision.affinity.completion.runtime.stop.model.check"
```

To repeat the live comparison, use the capture code at 4200a4bd and
its parent 561e1983 for all server sources. Follow the
[native preparation](../../../decision/#reproduce) for a disposable
tree with the corresponding audited graph, Blood 0.0.19 and Rattle
3237c149. Set tree and graph as in that procedure. This experiment
built the library theorem and Blood checks as concurrent work.
It reused source-matched Rattle dependencies. It did not publish
a Rattle server. The earlier graph failed the current fixture audit
and was discarded before measurement.

```sh
out=$(mktemp -d)
mkdir "$out/plain"
git archive 561e1983 src/csharp tests/library/csharp global.json Directory.Build.props | tar -xC "$out/plain"
(cd "$out/plain" && dotnet build tests/library/csharp -c Release --disable-build-servers)
python -B -m "$p.publish.capture" "$out/plain" "$out/traced" --prepare
suffix=tests/library/csharp/bin/Release/net11.0/Checks.dll
run=(python tools/netns.py python -B -m "$p.publish.capture" "$out/plain/$suffix" "$out/traced/$suffix")
"${run[@]}" --controls > "$out/controls.jsonl"
rc=0
"${run[@]}" "$tree" "$graph" > "$out/pair.jsonl" || rc=$?
echo "$rc" > "$out/pair.status"
"${run[@]}" --controls --reverse > "$out/review.jsonl"
"${run[@]}" --isolated 2 > "$out/alone.jsonl"
python -B -m "$p.publish.replay" "$out"
```

Preserve failures and use `--isolated N` to repeat a failed placement
without compilers. The host denied namespaces. We used exclusive
ephemeral loopback ports. The client and server alternated CPUs 0
and 1. Compilers shared CPU 0. Other development builds and checks
shared the four-CPU quota. Wall times do not establish a ranking.
The controls used the same two binaries and a fresh process per stop.
The independent repeat did not include the compiler episode.
