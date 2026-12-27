# Did the reader survive shutdown?

A late check of the host's `failed` line cannot answer that question.
In the [original run](https://github.com/davidfowl/wirelab/issues/10#issuecomment-8118650014)
the .NET fixed-body schedule failed alongside other work. There were no
host timestamps. Two separate repeats passed. The original miss stands.

The [portable observer](../../../../../conformance/shutdown.py) starts
the clock before sending stop. The peer sends more input halfway through
the 1,000 ms grace period. The observer checks for premature activity
through 950 ms, then waits for the line. It must finish checking it
**before 1,350 ms**, even if the observer itself was delayed. Socket EOF
and the final stop report come later. A separate 2,000 ms body timer
must stay out of these trials.

## Put the delay on each side of the pipe

[Eight Linux runs](trials.jsonl) with a disposable .NET 11 Release adapter,
in ms from stop. The server stamps delivery immediately before invoking
the cancellation callback, then the handler catch and the return from
writing the line. The observer stamps receipt after validating the line
and samples the verdict clock separately. Columns are rounded here.

| Body | Delay | Delivery | Catch | Write returned | Received | Checked | Portable verdict |
|---|---|---:|---:|---:|---:|---:|---|
| Fixed | None | 1004 | 1005 | 1010 | 1013 | 1013 | Pass |
| Fixed | Before reading | 1006 | 1007 | 1008 | 1480 | 1480 | Fail |
| Fixed | After receipt | 1005 | 1007 | 1009 | 1009 | 1509 | Fail |
| Fixed | Timer | 1405 | 1407 | 1410 | 1413 | 1413 | Fail |
| Trailers | Timer | 1410 | 1423 | 1425 | 1429 | 1429 | Fail |
| Trailers | After receipt | 1005 | 1007 | 1007 | 1007 | 1508 | Fail |
| Trailers | Before reading | 1004 | 1006 | 1006 | 1451 | 1451 | Fail |
| Trailers | None | 1002 | 1006 | 1008 | 1008 | 1008 | Pass |

The observer sleeps 500 ms either immediately before consuming the line
or immediately after receipt. In the timer control only, the wrapper
sleeps 400 ms between entry and delivery. Replay reconstructs the crossing
from timestamps before checking labels. It rejects ambiguous gaps. A
receiver can see bytes before the sender returns from writing, so replay
does not order those two events. After a rejection we collect the final
`stopped TimedOut 0` within the existing allowance to let the trace flush.
Only passing schedules test restart.

[Lean](Report.lean) gives two ordered histories with identical wait
and check times and opposite answers about the catch. An early receipt
bounds the catch from above. Late delivery bounds it from below given
that the catch follows that callback. These are implications about ordered
events. Identifying those events in a live process depends on the probes,
the shared Linux monotonic clock, the matching report and the absence of
a competing deadline. The instrumentation changes scheduling. These trials
cannot identify the cause of the earlier miss or estimate its frequency.

## Repeat from the repository root

```sh
probe=tests.server.shutdown.reader_clock.single
python -B -m "$probe.replay"
python -B -m unittest "$probe.test_single"
lean -DwarningAsError=true tests/server/shutdown/reader_clock/single/Report.lean
out=$(mktemp -d)
DOTNET_PROCESSOR_COUNT=4 python -B -m "$probe.capture" "$out/trials.jsonl"
python -B -m "$probe.replay" "$out/trials.jsonl"
```

The recorded run used SDK 11.0.101, runtime 11.0.1 and Python 3.12 on
the server sources at 6300dd02. Each process uses the same pair of
assemblies within one capture. The JIT test host serializes the snapshot
so the library retains Native AOT analysis. This experiment does not
exercise a Native AOT executable. Keep the full output if a repeat misses
a control. The verdict for a late check stays a failure.
