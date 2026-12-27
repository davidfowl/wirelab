# Can the reported peak fall?

**Accept the measured startup cost for the ordinary 128-slot .NET 11
JIT listener in this local repeated-start exercise.** Keep the shared
gate. It protects ownership through registration, cancellation and
rollback. The old loop stays a negative control. This resolves
[#234](https://github.com/davidfowl/wirelab/issues/234) by the reviewed
budget option. It leaves production traffic, fresh process startup,
Native AOT and memory qualification outside the decision.

The [first two runs](../) each met the timing targets and failed the
process memory check. All three reported decreases occurred when one
queued GET followed 128. We kept both archives and their failing exits.

## What .NET reads

On Linux, [.NET 11.0.1](https://github.com/dotnet/runtime/blob/v11.0.1/src/libraries/System.Diagnostics.Process/src/System/Diagnostics/ProcessManager.Linux.cs#L100-L121)
reads VmRSS for WorkingSet64 and VmHWM for PeakWorkingSet64.
[Linux documents both as approximate](https://man7.org/linux/man-pages/man5/proc_pid_status.5.html).
The upstream [status reader](https://github.com/gregkh/linux/blob/v6.18.64/fs/proc/task_mmu.c#L42-L71)
reports the larger of current RSS and a stored high-water mark.
Reading the status file does not update that stored maximum.
[Updating it](https://github.com/gregkh/linux/blob/v6.18.64/include/linux/mm.h#L2839-L2862)
and sampling the current RSS can use different counter paths.
A reported peak can fall. None of this identifies the cause of a
particular earlier reading.

The two status reads check what the runtime could have seen. They
share a source with .NET. [smaps_rollup](https://man7.org/linux/man-pages/man5/proc_pid_statm.5.html)
gives a separate snapshot of resident memory. It cannot reconstruct
the historical maximum. We never clamp a value or subtract a discrepancy.

## Decision before capture

[Two complete runs](https://github.com/davidfowl/wirelab/issues/234#issuecomment-8124718445)
of one build. Preserve all [timing limits and vetoes](../) for each
of 16 combinations per run. Publish the original strict peak result
separately. For the local startup decision alone, a decreasing pair
of .NET peaks needs both of the following.

1. Each .NET peak lies between its two Linux high-water readings.
2. Both later Linux readings are strictly lower than both earlier ones.

For example, status intervals [7, 8] then [4, 5] can corroborate peaks
7 then 5. Intervals [6, 7] then [5, 6] touch. They fail even with
the same two peaks. [Lean](Bracket.lean) proves that checking the
four cross-pairs is equivalent to separating the sorted intervals,
given containment. Tests compare both rules on the real readings
and boundary cases. These checks assume accurate inputs.

After the last socket closes, stop the batch CPU and allocation
counters. Pause the host and read status. Resume for a fresh process
snapshot, pause again and read status and rollup. Verify PID and
process start time at both pauses. Complete this before queuing the
next batch. The first pause can affect scheduling and memory in the
second batch. Both depth orders are required. Repeated starts share
a process and the two archives share a machine.

## Two complete runs

Each run used 96 fresh processes on the same shared Linux x64 host and
one unmodified server library. Across both runs, 9,600 measured starts and
1,920 warmups served 743,040 GETs. Each combination had 300 measured
starts. The worst value in each column can come from a different group.

| Run | Fewest joint hits | Worst p95 | Worst p99 | Max including warmup | Strict .NET peak |
|---|---:|---:|---:|---:|---|
| [First](first.jsonl.gz) | 253 | 9.372 ms | 20.011 ms | 339.341 ms | Pass |
| [Second](second.jsonl.gz) | 264 | 9.410 ms | 13.207 ms | 217.947 ms | Pass |
| Required | ≥150 | ≤30 ms | ≤100 ms | <1,000 ms | No decrease |

The first run included two measured launches beyond 100 ms. The slower
clock reached 111.590 ms and 134.537 ms. Neither launch exceeded the
one-second guard. No measured launch in the second run exceeded 100 ms.

Below are medians of per-process medians in ms. CPU and allocated bytes
are medians of batch totals divided by 25 starts, including host work
and shutdown. Client send to reply includes queuing the remaining GETs.

| Run | GETs | Front reply | Last handler | Send to reply | Server CPU | Reader CPU | Managed bytes/start |
|---|---:|---:|---:|---:|---:|---:|---:|
| First | 1 | 0.196 | 0.137 | 0.225 | 1.651 | 0.281 | 193,610 |
| Second | 1 | 0.196 | 0.136 | 0.228 | 1.629 | 0.273 | 194,893 |
| First | 128 | 0.360 | 3.879 | 2.891 | 12.458 | 5.363 | 673,215 |
| Second | 128 | 0.314 | 3.842 | 2.767 | 11.827 | 5.051 | 671,755 |

At depth 128 the smallest observed per-process median front replies
were 0.187 and 0.176 ms. The fastest individual replies were 0.107 and
0.117 ms. These are sample minima. The [earlier runs](../) with no
pause had median front replies of 0.408 and 0.392 ms. No server
optimization was tested here.

### What happened to the counters?

| Observation | First | Second |
|---|---:|---:|
| Decreases in .NET peak between batches | 0/96 | 0/96 |
| VmHWM fell during a pause | 19/192 | 17/192 |
| VmHWM fell from end of first pause to start of second | 30/96 | 27/96 |
| .NET peak outside the adjacent VmHWM readings | 2/192 | 3/192 |
| Largest observed rollup RSS | 46.42 MiB | 46.15 MiB |
| Rollup RSS minus .NET working set | −8 to +504 KiB | −348 to +512 KiB |

All five outlying .NET peaks were 4 or 8 KiB below the lower adjacent
reading. In process 30 of the first run, Linux reported 45,957,120
bytes, .NET reported 45,948,928 bytes, then Linux reported 46,186,496
bytes. At the next pause all three readings were 45,953,024 bytes.
The two Linux intervals moved down while the .NET value went up.
Three sequential reads need not be ordered. The bracket rule
is conservative and applies only to a falling pair of .NET peaks.
**Neither new run needed this exception.** No result here certifies a
memory ceiling, a leak diagnosis or a change in throughput.

## Independent review

At cf50563a, `admission_gap_reviewer` replayed both archived decisions
from a separate checkout, verified that the old archives still failed
and recounted the starts. `allocation_review` checked the raw timings
and counter comparisons separately. Both supported accepting this local
cost conditional on the lifecycle controls. Neither reran the live
server. A synthetic decrease exercises the corroboration rule and
preserves the strict failure even when the local decision passes.

The live controls passed at the same library revision. Both setup
and cancellation preserved the borrowed backlog. All 18 async held
joins waited. Omitting the joins returned early in all 18. The
scripted transport passed 1,000 schedules. The 48 registration traces,
extra-worker control, live idle checks, gate proof and bounded TLC
startup checks passed. The old implementation remains excluded.

A [clock sensitivity check](test_accounting.py) assumes a constant
offset per process between Stopwatch and the client clock. Each host
read starts after the client's first sample. The smaller of the two
observed gaps bounds the extra reply delay consistent with both
handshakes. Charging this full amount to every reply added at most
97,950 and 94,719 ns. The minimum joint hit counts became 253 and 263.
All cells still passed. This does not cover drift or correct for
scheduling delay.

## Reproduce

Use the [parent environment and lifecycle commands](../#reproduce)
including the same affinity and server GC settings. Start from the
repository root. On Linux allow the launching process to read its
child's status, stat and smaps_rollup. The archives store only process
identity, clocks, counters and build and schedule metadata. Replay
does not require a live process.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
p=tests.server.shutdown.slot_start.front
m=$p.budget.accounting
python -B -m "$m.replay"
python -B -m unittest "$m.test_accounting" "$p.budget.test_budget" \
    "$p.native.repeat.test_repeat" "$p.native.test_native" "$p.cold.test_replay"
```

To collect a fresh pair, run separately from the controls and other
timing jobs. The two commands share one build and use loopback.

```sh
out=$(mktemp -d)
python -B -m "$m.capture" build "$out/tree"
for run in first second; do
    python -B -m "$m.capture" run "$out/tree" >"$out/$run.jsonl"
done
python -B -m "$m.replay" "$out/first.jsonl" "$out/second.jsonl"
```
