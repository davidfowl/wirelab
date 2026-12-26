# Was the body cancelled early, or did we observe it late?

[#160](https://github.com/davidfowl/wirelab/issues/160) follows [#10](https://github.com/davidfowl/wirelab/issues/10) and [the late observer experiment](../../../../docs/JOURNAL.md#162--was-the-observer-late). Both early and ordinary cancellation can produce the **same inconclusive observation**. Two different ordinary runs also missed the upper limit. Their traces place the delays in different intervals. The original historical failure has no corresponding trace and remains unexplained.

## Run the experiment

Use the project SDK 11.0.101, runtime 11.0.1 and Lean 4.19 on Linux x64. Run from the repository root. This host denied network namespaces. Each trial uses a fresh process and an ephemeral loopback port.

```sh
source env.sh
d=tests/server/shutdown/read_origin
pkg=tests.server.shutdown.read_origin
lean "$d/Window.lean"
python -m unittest "$pkg.test_run"
python -m "$pkg.run" --replay "$d/repeat.jsonl"
python -m "$pkg.run" --replay "$d/refresh.jsonl"
# Expect nonzero with ordinary failures on rows 9 and 11, numbered from zero.
python -m "$pkg.run" --replay "$d/first.jsonl"
```

Capture independently. Keep the files even on failure. Each invocation requires a new output file.

```sh
work=$(mktemp -d)
python -m "$pkg.plain" --keep "$work/plain.jsonl"
python -m "$pkg.run" --keep "$work/traced.jsonl"
```

The [plain driver](plain.py) runs the unchanged adapter and schedule. The [diagnostic](run.py) uses a [private build](probe.py) of the same sources at eefd62c. Both run three pairs per phase, alternating which member starts first. One member adds a runnable process on the same CPU. Observer and child inherit affinity to the first available CPU, here CPU 0. Other work, including the native compiler bootstrap, continued on this four-CPU quota host. The runs are consecutive, with no claim that external load was identical.

## Three clocks in one exchange

The [portable schedule](../../../../conformance/shutdown.py) opens an idle connection, a partial request and one unfinished upload. The application consumes the first byte. The client pauses for half the body budget, advances the body or unfinished trailer by a byte, then requests graceful stop. Closing idle connections must leave the existing read under its original budget.

* The lower silence guard ends 950 ms after the client starts sending. If readiness is observed after 1,000 ms during that guard, the schedule fails as inconclusive.
* The host starts its body clock during admission. The [host trace](ReadTrace.cs) records that origin and brackets CancelAfter. Stop has a separate 5,000 ms grace. The normal body setting is 1,000 ms. A control arms only the active pull timer for 750 ms while keeping the logical budget unchanged.
* The upper guard requires observing the adapter's `failed` line less than 1,350 ms after the client receives `reading`. That line follows cancellation handling and a rejected drain retry. On success the portable gate also checks closure, stop without successor dispatch and restart on the same port.

Linux Stopwatch and Python monotonic timestamps are assumed comparable in nanoseconds. The check requires nanosecond Stopwatch ticks and cross-process ordering. `paused` and `paused_hi` bracket the portable origin. `caught` is the application catch, an upper bound on cancellation time. `failed` precedes file output and the control line. `published` follows the completed line write. A fast reader can record `observed` before the writer samples `published`. File output, scheduling and the measurement code itself can add delay.

## Where the two ordinary failures occurred

All times below are milliseconds from the observer's lower bracket for the upper guard. The last column uses the portable check's own stamps.

| [First run](first.jsonl) | Catch | Before log write | After line write | Observer sample | Portable |
|---|---:|---:|---:|---:|---:|
| 9 · fixed body | 1,144.93 | 1,287.00 | 1,389.71 | 1,394.89 | **1,404.9** |
| 11 · trailers | 1,372.77 | 1,393.48 | 1,416.74 | 1,423.48 | **1,423.8** |

Both had a competitor. In row 9, time after the catch contributed to the miss. The publication bracket spans the limit, so the exact side of the limit on which the write completed is unknown. Row 11 already exceeded the limit at the catch. Neither sample identifies the timer callback instant. Both failures aborted before restart. Ten other ordinary trials passed.

All twelve [plain runs](plain.jsonl) passed. Reviewer `replay151` independently rebuilt 0333b6e and matched both instrumented assembly hashes. All twelve [repeat trials](repeat.jsonl) passed, including 1,281.6 and 1,270.8 ms at the two positions above. Median runnable wait for the observer thread over each whole trial, sampled via Linux schedstat, was 12.9 and 20.5 ms without and with competition in the first run, 26.2 and 46.0 ms on repeat, and 23.7 and 39.2 ms in the plain run. This is neither server scheduling time nor a delay attributed to any one step.

## Eight controls in each instrumented capture

For each phase the short timer alone produced an early readiness failure. The portable driver killed the process before the host trace was available. No catch time is inferred for those rows. Pausing the observer until send plus 1,100 ms gave an inconclusive lower-guard failure with **either** timer. The first run measured arm-to-catch intervals of 752.7 and 998.2 ms for fixed bodies and 759.4 and 1,007.9 ms for trailers. Finally, delaying consumption until 1,500 ms after `reading` exceeded the upper limit with the normal timer even though the completed line write was witnessed inside the limit. All eight controls reproduced.

[Window.lean](Window.lean) proves the ambiguity with two histories, then establishes sufficient bounds for early cancellation and delayed observation. The argument assumes a common clock and one pending read. It does not verify the CLR timer or command pipe. The reviewer reproduced six Lean results and found impossible stop durations and conflicting diagnostics accepted at 0333b6e. Replay now checks the stop interval, half-budget wait and timeout messages against the samples. Nine tests cover the retained failures and altered records. Replay cannot authenticate a capture.

## Rechecking the reader change in #157

The [plain](plain-refresh.jsonl) and [instrumented](refresh.jsonl) schedules ran again against 5afc2ef, using the drivers at 3f034c8. Both sets of twelve ordinary trials passed and all eight diagnostic controls failed in the expected way. The body and trailer cases still distinguished an early catch from a late observation. The original two misses remain release evidence against the earlier build. These shutdown schedules do not run the repeated busy-client workload in #4. Two additional tests check the refreshed capture and both plain series.

## Integration replay

At [9add127](https://github.com/davidfowl/wirelab/commit/9add127), all twelve
[plain](plain-integration.jsonl) and twelve [traced](integration.jsonl)
ordinary trials passed on CPU 0 while the compiler bootstrap ran. The plain
library hash differed from both prior captures. Only the traced build maps
its source path to a fixed directory. Its library hash matched the refresh.
The median observer wait without and with competition was 17.6 and 40.9 ms
in plain trials, 14.2 and 20.9 ms in traced trials. These are whole-trial
observer waits. The delayed lower controls measured server arm to catch
at 757.0 and 999.5 ms for bodies, 763.0 and 1,006.1 ms for trailers.
All four produced an inconclusive observation. All eight controls reproduced.

Reviewer `review139` reproduced the six Lean results and saved verdicts,
including rows 9 and 11, then found two replay gaps. The old replay accepted
a guard ending before 950 ms and conflicting elapsed times for one sample.
The updated tests reject eight altered records across those two cases.
The two times in the diagnostic are rounded separately to tenths of a
millisecond. Replay allows one tenth of a millisecond between their implied
origins. It cannot detect a consistently fabricated timeline.
