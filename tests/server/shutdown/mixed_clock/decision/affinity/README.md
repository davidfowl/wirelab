# Was the report already in the pipe when the reader looked?

[Issue #235](https://github.com/davidfowl/wirelab/issues/235) · [Writer decisions](../)

Local policy for [shutdown.mixed.expire](../../../../../../conformance/shutdown.py#L519-L531)
gives the two resumed readers one second **together**. Leave writer 1
paused. Verify the full 16 MiB from writer 2, EOF and `written 2` before
resuming reader 3. Require the same length, EOF and `written 3` before
the deadline. Keep the extra second for stop and require a clean restart.

After EOF, sample the unbuffered host pipe before reading its next line.
A complete line already waiting leaves no further publication to wait
for. An empty pipe cannot predict the write task's result. Preserve the
original verdict even if the joined tasks eventually report success.

Keep the same two logical CPUs and alternate which endpoint shares a CPU
with real compiler work. Compare client runnable wait during the body and
report separately with the server's transport continuation, final check
and report. Count build overlap only when both compiler counters advance
around every resumed read. Retain the cold controls and any failures.

## Did the order failure recur?

**No.** Both the [first capture](native.jsonl) and [independent
repeat](review.jsonl) passed eight stops and restarts. All 32 resumed
reports had ten bytes queued at the sample. Every later line was the
expected `written 2` or `written 3` plus LF. This cannot tell us what
was buffered during the [original failure](https://github.com/davidfowl/wirelab/issues/235)
or dismiss [the recorded misses](../../CONTENTION.md).

* In [stop 3](native.jsonl#L3) the first line was available, yet the
  report window took 10.439 ms, including 7.514 ms of recorded client
  runnable wait. The final observation was 10.428 ms after the snapshot.
* In [the repeat](review.jsonl#L3), the server finished printing report
  3 about 260.6 ms before the client finished sampling it. Of that,
  209.3 ms elapsed before the client saw EOF. Only 0.457 ms elapsed
  after the snapshot. The read of body 3 included 243.5 ms of runnable
  wait. The gap from its closing scheduler sample to the opening report
  sample included another 12.0 ms. The counters do not locate the
  delivery of an individual byte.
* Both runs saw the longest interval from a successful final check to
  the application observing success in **the first stop after the
  compilers exited**. It was [679.4 ms on writer 2](native.jsonl#L7)
  then [184.6 ms on writer 3](review.jsonl#L7). Those intervals include
  buffer release, task completion and continuation scheduling. We
  cannot assign the gap to one of them. Next bracket buffer release
  and publication during unforced stops.

### How much time did each side use?

Each cell gives first / repeat in ms. Client wait is the runnable
counter delta during read 2. All other times are from the portable
stop origin. The transport mark is the continuation after the socket
await. The application mark is when the adapter observed the write
task. The last column ends when the reader observed report 3.

| Stop | Shares CPU 0 with builds | Client wait 2 | Transport 2 | Application 2 | EOF 2 | Report 3 |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Before | 0.01 / 0.03 | 42.2 / 48.3 | 48.9 / 52.7 | 55.3 / 56.6 | 95.3 / 77.8 |
| 2 | Before | 0.03 / 0.01 | 53.2 / 33.9 | 57.7 / 38.2 | 61.4 / 40.5 | 99.1 / 63.4 |
| 3 | Client | 78.44 / 37.80 | 128.3 / 79.9 | 136.2 / 84.3 | 148.7 / 93.4 | 291.8 / 428.2 |
| 4 | Server | 16.59 / 0.05 | 71.0 / 87.8 | 104.3 / 130.2 | 118.7 / 144.3 | 171.9 / 220.2 |
| 5 | Server | 4.83 / 0.02 | 588.5 / 101.6 | 639.9 / 115.0 | 659.0 / 131.0 | 723.3 / 196.1 |
| 6 | Client | 35.76 / 235.93 | 59.1 / 258.3 | 65.1 / 263.0 | 75.9 / 281.6 | 156.7 / 380.8 |
| 7 | After | 0.05 / 0.24 | 106.8 / 176.2 | 786.9 / 196.1 | 819.1 / 210.5 | 952.4 / 490.0 |
| 8 | After | 0.01 / 0.04 | 30.1 / 33.6 | 36.1 / 37.0 | 38.7 / 40.7 | 60.7 / 65.1 |

On Linux x86-64, four CPUs of quota, the driver and .NET host used
separate logical CPUs 0 and 1 with `DOTNET_PROCESSOR_COUNT=2`. The
driver sampled the main threads' masks after the third pause. The
test assumes children and workers inherit their masks. It cannot
exclude other jobs. Blood 0.0.19 and native Rattle 3237c149 both
advanced around all 16 loaded reads at 100 ticks/s. This brackets
activity without requiring continuous contention. Both compiler
actions exited zero in both runs. Reviewer `native_build` prepared
the audited theorem inputs with cached dependencies. We ran the
library theorem action and built the Blood checks executable. This
does not verify a complete Rattle release or exercise Blood shutdown.

Reviewer `independent_wave` rebuilt the disposable .NET 11.0.101
probe from f6555017 in a separate tree on the same host. Both
captures exited zero. The final archive rows record the hashes.
Native outputs matched across runs. The .NET binaries differed,
including embedded debug paths. Measurements cover these instrumented
builds and CPU placements only.

## What can the count prove?

The portable [host process](../../../../../../conformance/shutdown.py#L438)
uses a pipe with buffering disabled. [Capture](capture.py) leaves the
reader, exact response checks and timers in place. It wraps the
`control_line` call inside [mixed_report](../../../../../../conformance/shutdown.py#L98-L124).
After each full resumed body and EOF, Linux `FIONREAD` gives the number
of unread bytes without consuming them. We compare it with the length
of the next line **including LF**. Ten bytes cover `written 2` and LF.
Fourteen could contain either `interrupted 1` or `interrupted 3`.
We need the actual line to tell which.

[Lean](Queued.lean) proves that, if the queued prefix covers that many
bytes, the later observed line was already complete. Time from the end
of the snapshot to the final sample is then a lower bound on elapsed
time since line availability at that final sample. It includes the
observer's own work and preemption. The proof assumes one reader, FIFO
order, no read ahead or loss and an instantaneous count inside the
measurement interval. It gives no timestamp for kernel publication.
[TLC](model/) explores all six writer orders and fragmented lines for
the first report. Removing the one-reader assumption or forgetting LF
breaks the inference. The [joined-task model](../model/) separately
explains why neither EOF nor report order decides the task outcome.

[Replay](replay.py) checks the first observed line against the unmodified
portable observation. It bounds pending bytes by the remaining writers'
[print brackets](../../Clock.cs#L47-L63) and the final stop line. This
assumes each completed `Console.WriteLine` has flushed, ASCII reports,
no extra output, and stop only after the reports join. A sample during
printing need not see a whole line. The check cannot authenticate a
consistent rewrite of the trace.

The body and report observations each bracket the client's
`/proc/thread-self/schedstat` counters. The interval between them includes
reading the compiler counters. Keep its runnable wait separate too.
As in [the earlier measurements](../../placement/), counter updates need
not coincide exactly with the clock reads. CPU charges can cross a
short boundary. No subtraction gives the server's CPU time.

## Reproduce

Run from the repository root. Replay verifies the archived observations.
Only a successful capture with a verified archive counts as a passing run.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
p=tests.server.shutdown.mixed_clock.decision
d=tests/server/shutdown/mixed_clock/decision/affinity
lean -DwarningAsError=true "$d/Queued.lean"
python -B -m "$p.affinity.model.check"
python -B -m "$p.model.check"
python -B -m unittest "$p.affinity.test_replay" "$p.test_replay"
python -B -m "$p.affinity.replay" "$d/native.jsonl"
python -B -m "$p.affinity.replay" "$d/review.jsonl"
```

Follow the [parent procedure](../#reproduce) to build the temporary
.NET probe and prepare a disposable native tree and audited graph from
88b98338. Use fresh output locations. Run the following in place of
the parent native driver. Both recorded runs used serial ephemeral
loopback ports because the host denied network namespaces.

```sh
status=0
python -B tools/netns.py python -B -m "$p.affinity.capture" "$app" "$tree" "$work/graph.json" \
  >"$work/native.jsonl" 2>"$work/compilers.log" || status=$?
echo "$status" > "$work/native.status"
python -B -m "$p.affinity.replay" "$work/native.jsonl"
```
