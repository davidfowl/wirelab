# What happened after the first unexpected report?

[#235](https://github.com/davidfowl/wirelab/issues/235) · [Original pressure comparison](../) · [Portable schedule](../../../../../../conformance/shutdown.py)

The client received a full 16 MiB reply and EOF on connection 2.
It then read `interrupted 3` where it expected `written 2`. That is a
failed shutdown. It does not tell us how writer 2 finished.

## Why replay lost the original failure shape

The portable test stops resuming peers on the first mismatch.
The ordinary replay required measurements for **both** resumed readers.
It rejected even a complete report sequence if reader 3 never ran.
[The regression](../test_pressure.py) takes the two forced traces,
keeps only fields available to the ordinary observer and checks the
original failure is still returned. It does not synthesize any clocks.

| First report | Remaining writer reports, in either order | Stop | Writer 2 reported |
| --- | --- | --- | --- |
| interrupted 3 | interrupted 1, written 2 | stopped TimedOut 0 | written |
| interrupted 3 | interrupted 1, interrupted 2 | stopped TimedOut 0 | interrupted |

The [ordinary decoder](../../runtime_async/replay.py) checks the complete
sequence. The first report can be late on a failed stop. No passing
case gets extra time. A missing line, duplicate writer, wrong body size,
missing EOF or later reader makes the evidence invalid. Recovery must
fit the original two seconds. A complete ordinary trace identifies the
reported result. The diagnostic trace also observes the application
check, task status and printing intervals.

### From the model to the same decoder

The [earlier model](../../runtime_async/report/model/) ends at the first
report. [Recovery.tla](../Recovery.tla) continues after `interrupted 3`.
The paused clients stay paused. Writers can publish independently.
The observer takes FIFO lines until the joined stop or a timeout.
Weak fairness excludes indefinite stuttering. A timeout can leave
an incomplete prefix. The model assumes three writers, one reader,
intact lines, correct status reporting and no successor. It abstracts
wall-clock time, the runtime scheduler and the transport.

TLC checked 55,262 distinct states. Four negative checks asked it to
exclude one outcome and order at a time. Each produced a witness with
14 bytes queued at EOF. The [runner](../recovery.py) sends the exact
four lines from each trace to the Python decoder and requires the
matching writer result. It rejects all 16 proper prefix cases, counting
the empty prefix once per witness. These traces cannot identify which
order occurred in the historical incident.

## Matched compiler load

This exercise changes the conditions around the .NET listener.
The shipping listener and time allowances stay fixed. Pause three
16 MiB responses, keep 1 paused, resume 2 then 3 within one shared
1,000 ms grace interval, and check expiry, stop and restart. Run the
ordinary and traced adapters in pairs. Alternate which starts first
and invert the order in a second episode.

A pair before and after the builds provides controls. During the builds
both endpoints share CPU 0 with both compilers for up to 24 stops,
four times the attempts in each earlier episode. These are correlated
observations. The compiler counters are Linux process ticks including
waited children. A positive delta shows recorded activity across the
read. Zero cannot establish overlap. Neither guarantees scheduling
throughout the read. If a compiler exits during an attempt, retain the
portable result and fail the overlap check. Never replace a missing
counter with a final tick or run the remaining loaded cases as controls.

### Discarded attempts

The initial disk-backed pair was invalid. Blood ran out of space in
the first episode after the 24 loaded attempts. One after-control also
failed to start. The first loaded read had no measured Rattle tick.
The reverse controls both hit the storage limit. The second Blood
process could not initialize its store, two stops reported I/O errors
and the remaining Rattle action was terminated. Neither build pair
counts. The rerun used fresh temporary build directories in shared
memory. Keep the invalid attempts separate from the retry totals.

### What crossed the one-second deadline?

**47 of 48 stops during builds passed.** Both compiler counters
advanced during every resumed read. All four compiler processes
exited successfully and all eight before/after controls passed.
Neither order reproduced the first-report mismatch. The reverse
episode returned status 1 and replay must keep it red.

The [first series](one.jsonl) covered 82.44 s of the concurrent builds.
The [reverse series](two.jsonl) covered 72.07 s. These intervals run
from the beginning of the first loaded stop to the end of the last.
The compiler processes continued beyond them. The table gives separate
maxima in milliseconds across each set of 24 attempts. The final
application check is visible on the 12 traced attempts in each set.

| Order | Reader | Runnable wait during body read | Final application check | Client EOF | Client observed report |
| --- | ---: | ---: | ---: | ---: | ---: |
| First | 2 | 310.10 | 368.34 | 518.54 | 518.74 |
| First | 3 | 314.93 | 762.49 | 836.23 | 836.50 |
| Reverse | 2 | 303.22 | 290.09 | 424.13 | 424.36 |
| Reverse | 3 | 489.62 | 748.17 | 1,158.91 | 1,159.99 |

In reverse row 16, the ordinary host reported `written 2` and
`written 3`. Both bodies arrived in full. The client observed the
first report at 419.96 ms. At its last payload sample for 3, 1,026.32 ms
had elapsed and the pipe held no bytes. At EOF the pipe held ten.
The portable guard correctly failed this attempt. The second report
was observed 159.99 ms after the limit.

The client's read of body 3 charged 33.22 ms of CPU and 489.62 ms of
runnable wait. These counters exclude the time asleep. No server-side
timestamps exist for that attempt. A separate .NET restore had just
exhausted workspace storage while preparing the standalone suite.
The compiler trees were in memory. Keep this miss in the record.
The overlap with storage pressure means that assigning the delay to the
compilers, disk or listener alone would be unjustified.

The [controlled mismatch traces](controls.jsonl) and their
[reverse order](reverse.jsonl) exercise the earlier two application
decisions. They are separate from this missed deadline.

### Could the client alone cause a late verdict?

In a [separate control](observer.jsonl), the [driver](../observer.py)
paused the client for one second only after sampling the report pipe
for writer 3. At 67.70 ms the complete ten-byte line was queued.
The client observed it at 1,068.57 ms. This reproduced the grace
failure with no added wait in the server. The loaded failure had
an empty pipe at the last payload sample.

[Visibility.lean](../../runtime_async/Visibility.lean) bounds the first
unread byte between the last empty sample's **start** and the first
positive sample's **end**. Replay instantiates the theorem with all six
actual brackets for reader 3 in each run.

| First byte becoming visible after the stop signal | Lower bound, exclusive | Upper bound, inclusive |
| --- | ---: | ---: |
| Loaded miss | 1,026.314127 ms | 1,158.803685 ms |
| Forced observer wait | 65.336776 ms | 67.585051 ms |

Under the single-reader FIFO and clock assumptions, a timely report
waiting unread cannot explain the loaded miss. These bounds locate
neither the application check nor the final socket send. The control
shows a different path to the same error.

In the [standalone server run](portable.json) all 374 profile
schedules, 3,486 server handoff schedules and 48 request body
schedules passed. This includes all 24 shutdown schedules. The
mixed stop reported 1,127.4 ms and restarted. The one-second
limit covers the resumed reads. Stop has a two-second allowance.
The server run used the same ordinary adapter binaries on CPUs 2,3
after the builds ended. It cannot supersede the loaded miss.

Lean checked 192 unread-byte observations and 96 pairs of print
intervals. All pairs had a forced order under the [earlier FIFO
assumptions](../#what-evidence-can-distinguish-the-two-outcomes).
Reviewer `allocation_review` reproduced the model and regression
at 5eb3d794 in a separate checkout. Both projected traces failed
with the prior replay because it required reader 3. At 212ed003 the
reviewer independently reproduced the single miss, checked the two
time windows and passed all 23 pressure tests.

## Repeat

From the repository root use .NET SDK 11.0.101, Lean 4.19.0,
the pinned TLC jar and Python 3.12.14. The archived comparison must
exit 1 with the reverse row 16 timeout. Test and model checks must
exit 0. The original shorter comparison remains independently replayable.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
m=tests.server.shutdown.mixed_clock
p="$m.pressure"
d=tests/server/shutdown/mixed_clock/pressure
python -B -m unittest "$p.test_pressure" "$p.test_probe" "$m.runtime_async.test_visibility" "$m.runtime_async.report.test_report"
python -B -m "$m.runtime_async.report.model.check"
python -B -m "$p.recovery"
python -B -m "$p.replay"
python -B -m "$p.replay" --late
```

For a new capture, build both .NET adapters as in the
[original instructions](../#reproduce) through the `apps` assignment on the revision containing these
tests. The measured C# sources are from 4fb95d99. Preserve the `apps`
array and `out` directory from those instructions. For the compiler
workload only, use a second checkout at 35bd8677 with its matching
native Rattle execution root and action graph. Use Blood 0.0.19.
This isolates changes to the server being measured from changes to
compiler inputs. The rerun linked the same immutable contract files
instead of copying them. No existing theorem or Blood executable was
reused as a build output.

Set `base` and `graph` to the matching execution root and graph file.
Reserve space for both compiler trees. Run sequentially on an isolated
Linux host or under an exclusive loopback timing lock. This host denied
network namespaces. The two compiler episodes hold a single CPU each.
The forced controls use separate client and server CPUs. Keep all logs,
including the status from each invocation. Do not abort the second
episode if the first records a miss.

```sh
bash "$d/prepare.sh" "$out/one" "$base" 35bd8677
bash "$d/prepare.sh" "$out/two" "$base" 35bd8677
python -B -m "$p.capture" "${apps[@]}" "$out/one" "$graph" --late > "$out/one.jsonl"
python -B -m "$m.runtime_async.report.capture" "${apps[@]}" --controls --reverse > "$out/reverse.jsonl"
python -B -m "$p.capture" "${apps[@]}" "$out/two" "$graph" --late --reverse > "$out/two.jsonl"
python -B -m "$m.runtime_async.report.capture" "${apps[@]}" --controls > "$out/controls.jsonl"
taskset -c 2,3 python -B -m "$p.observer" "${apps[0]}" > "$out/observer.jsonl"
python -B -m "$p.replay" --late "$out"
```

For the portable comparison build the remaining Release projects and
run the suite separately after the builds finish. The local run used
the existing .NET 11 package cache following a failed restore.

```sh
dotnet build examples/csharp -c Release --disable-build-servers
dotnet build comparison/boundary/csharp -c Release --disable-build-servers
dotnet build tests/library/csharp -c Release --disable-build-servers
taskset -c 2,3 python -B conformance/suite.py conformance/project.json --servers-only ".NET 11"
```
