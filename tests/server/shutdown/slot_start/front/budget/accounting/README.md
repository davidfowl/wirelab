# Can the reported peak fall?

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
