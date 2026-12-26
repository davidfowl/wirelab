# When was the writer running during shutdown?

[Issue #235](https://github.com/davidfowl/wirelab/issues/235) · [Lease and completion](../)

Apply the existing mixed-expiry rule. Keep writer 1 paused. Deliver
and check both 16 MiB replies, EOF and reports for writers 2 then 3
in one shared second. Keep the stop budget, restart, exact original
failure, callback and lease observations and both compiler progress
checks. Separate the client's runnable wait from the worker's.

Measure the worker at the end of the socket helper's final deadline
check and on both sides of the synchronous buffer reset. When the
continuation changes thread, leave the intervening CPU unknown.
Compare a sleep and an equal amount of thread CPU on writer 2 before
the reset completes. Both should increase wall time. Only the CPU
control should require 20 ms of CPU. Preserve the unforced verdict
even if a clock is inconclusive. Do not infer time blocked, a GC pause
or the source of the historical mismatch from missing CPU alone.

## What if reading the scheduler changes the observation?

[Two new series and one late stop](cost/) compare the modes on the
same assembly. The 2,787.8 ms failure has no worker clocks. A separate
observer control now preserves the dump while retaining the failure.

Use one instrumented .NET build in two modes. Keep the thread CPU call,
its narrow bracket and every portable check. In CPU-only mode skip
the scheduler file entirely. Omit its counters from the trace. A missing
wait must never be read as a zero wait. Expect shorter probe intervals
if the file reads account for the difference. Compare elapsed time in
the probe separately from time in the reset, client runnable delay
and compiler advances. Keep each order failure and each inconclusive
overlap even when the other mode passes. Neither mode is uninstrumented.

## One different failure before compilation

In [stop 2 of the fresh repeat](repeat.jsonl#L2), the client finished
reading writer 2's payload at 149.4 ms from the portable start. EOF
followed at 952.8 ms. The client recorded only 0.058 ms runnable wait
during that read. The adapter observed success at 930.0 ms, before EOF.
Below are the elapsed times from the server's
[final deadline check](../../../../../../../../src/csharp/HttpResponseBody.cs#L41-L53)
to that observation.

| Writer 2 interval | Elapsed ms | Thread CPU ms |
| --- | ---: | ---: |
| Final check to reset | 17.837 | 8.743–16.491 |
| Inside reset | 366.368 | 254.446–358.617 |
| Reset end to outside the lock | 172.678 | Unknown |
| Outside the lock to adapter | 175.540 | Unknown |

The [reset](../../../../../../../../src/csharp/ResponseBuffer.cs#L114-L126)
returns a large array with clearing enabled. A substantial part of the
reset interval was charged to its thread under the clock assumptions
below. The observation includes runtime work. It cannot price the
array clear alone. The scheduler recorded 107.145 ms more runnable
wait across the surrounding samples. They also included **94.620 ms
inside the post-reset probe**. Do not add the CPU and wait columns,
or assume this instrumented stop predicts the ordinary server's timing.

The client resumed writer 3 at 960.7 ms. The deadline callback sampled
the task pending and the last check saw cancellation. The client read
all 16 MiB and reached EOF at 1,047.4 ms. It expected `written 3` and
got `interrupted 1`, then `interrupted 3`. This stop earns no restart
credit. Neither of the two load compilers had started. The shared host
was not otherwise isolated. Keep the original #235 mismatch
open. That client was still expecting `written 2` when it received
`interrupted 3`.

## Which clock can bound CPU?

The [probe](WorkerClock.cs) uses a process-local thread token and
brackets each synchronous sample with the nanosecond stopwatch.
The initial version reads Linux scheduler counters and then calls
`clock_gettime(CLOCK_THREAD_CPUTIME_ID)`. The two counters have
different read times. Scheduler charges can lag. For example, the
[baseline control](controls.jsonl#L1) reported 1.527 ms more charged
CPU across writer 3's 0.470 ms gap. Keep raw charges separate.
A zero runnable delta alone cannot rule out preemption.

[Replay](replay.py) runs the [Lean calculation](Worker.lean) on
every comparable interval. Assume one physical thread per managed
thread token, a monotone CPU clock advancing at most as fast as wall
time and a common elapsed clock. For the reset, both reads surround
the target. Subtract all possible intervening time outside the reset
from the CPU change for a lower bound. For the preceding gap the
reads lie inside the target. Add the unsampled margins for an upper
bound. Clamp to zero and the target duration. The proof covers the
arithmetic given these assumptions. It does not verify Linux, .NET,
the placement of the calls or any particular scheduler outcome.

A different thread across the asynchronous continuation leaves the
gap's CPU unknown. A switch inside synchronous reset fails replay.
The [two-thread TLC model](model/) by handoff_model gives identical
observations for an inline continuation and an unrelated pool task.
Even a perfect clock would measure thread activity, not ownership.

Reviewer independent_wave found that charging two adjacent intervals
for the entire shared sample could pass at
[067c37e6](https://github.com/davidfowl/wirelab/commit/067c37e6).
[Tests](test_runtime.py) now check every pair on each token, reject
skipped tokens and check the order and effect of the delays. A one-tick
change inside the legal interval can still pass.

## Controlled changes

The [seven controls](controls.jsonl) keep the original four unexpected
lines. When the commit hold changed threads the pre-reset gap lasted
945.234 ms. Subtracting thread clocks there would have given a negative
number. Two more controls on writer 2 put either a sleep or a busy loop
inside the bracket before calling the real reset. Both stops passed.

| Delay | Elapsed ms | Thread CPU ms |
| --- | ---: | ---: |
| 20 ms sleep | 23.176 | 2.564–3.641 |
| 20 ms of thread CPU | 29.959 | 29.890–29.959 |

The delay control requires the two CPU intervals to fall on opposite
sides of 20 ms. A wide probe interval can make this test inconclusive.
It has no effect on any server deadline.

## Three unforced series

Each series pinned the listener and client to separate CPUs and
swapped which shared CPU 0 with both compilers. Each had two stops
before, four during and two after the builds. All three pairs of
compiler commands completed successfully. Their output hashes agree.

| Capture | Process exit | Stops passing | Loaded reads with both compiler counters advancing | Longest client runnable wait during one read |
| --- | ---: | ---: | ---: | ---: |
| [Initial](missed.jsonl) | 1 | 8/8 | 7/8 | 134.758 ms |
| [Independent](review.jsonl) | 0 | 8/8 | 8/8 | 62.649 ms |
| [Repeat](repeat.jsonl) | 1 | 7/8 | 8/8 | 360.118 ms |

In stop 5 of the initial run, the Rattle process clock was 448 ticks
before and after read 3. At 100 ticks per second that cannot establish
progress. The original strict replay still rejects the archive. The
tests separately check its individual shutdown outcomes and worker
clocks. In the repeat, replay succeeds on an accurate record of the
failed stop. It prints the unexpected line. No failed stop or missing
progress observation is converted to a pass.

In stop 5 of the independent run the server shared the compilers' CPU.
Writer 2 spent 20.096 ms between check and reset, with 18.760 ms more
runnable wait recorded. CPU bounds of 0.973–20.096 ms leave this
gap unresolved. Client wait was 0.036 ms. In stop 6 of the repeat
the client shared the compiler CPU and waited 360.118 ms reading body
2. The worker reset took 1.342 ms and both reports arrived on time.
The client and server intervals overlap and cannot be summed.

All 47 successful resets used the same token as their deadline check.
In four independent reset brackets the CPU lower bound was zero.
The follow-up below brackets the CPU call separately. A comparison
without scheduler reads is still open.
Keep the existing diagnostic and the ordinary workload separate.

## A slow probe can hide a known delay

After the C# update in [6c69676d](https://github.com/davidfowl/wirelab/commit/6c69676d)
we built the earlier probe again. Both delayed stops passed. The
[combined clock bracket](wide.jsonl#L6) left a 2.081–22.221 ms CPU
interval for the 20 ms sleep. The unchanged separation check failed.
The two clock reads around reset could have been 49.043 ms apart.

In [a new build](narrow.jsonl) the CPU clock comes **after** reading
scheduler counters at the start of reset and **before** them at the
end. Record two additional timestamps around the CPU call itself,
also at the post-check sample. Replay checks nesting and uses those
timestamps only when present. Earlier records keep their original
uncertainty. The new sleep took 23.184 ms with 3.084–3.740 ms CPU.
The spin took 24.052 ms with 24.049–24.052 ms CPU. All four forced
mismatches recurred. This comparison tests observability. It cannot
attribute the earlier failure to the intervening C# change or establish
precision under build load. The original three unforced series predate the revised probe.

## Reproduction and limits

Run from the root with Python 3.12, Lean 4.19 and the pinned TLC jar.

```sh
source env.sh
p=tests.server.shutdown.mixed_clock.decision.affinity.completion.runtime
d=tests/server/shutdown/mixed_clock/decision/affinity/completion/runtime
python -B -m unittest "$p.test_runtime"
python -B -m "$p.model.check"
python -B -m "$p.replay" "$d/controls.jsonl" --controls
python -B -m "$p.replay" "$d/narrow.jsonl" --controls
# Expected to exit 1 because the two CPU intervals do not separate.
python -B -m "$p.replay" "$d/wide.jsonl" --controls
python -B -m "$p.replay" "$d/review.jsonl"
python -B -m "$p.replay" "$d/repeat.jsonl"
# Expected to exit 1 with "no compiler progress around read".
python -B -m "$p.replay" "$d/missed.jsonl"
```

The initial controls and all three unforced series used the [capture at 067c37e6](https://github.com/davidfowl/wirelab/tree/067c37e6/tests/server/shutdown/mixed_clock/decision/affinity/completion/runtime/)
and the .NET sources at 7f7e2271. Each process reported server GC.
Reviewer independent_wave compiled a fresh probe in another checkout
on this host and verified the revised clock checks. The three builds
have different .NET binary hashes. Each remained fixed within its
series. Linux x86-64, four CPU equivalents, SDK 11.0.101, .NET 11.0.1.
The ordinary Release projects passed the .NET 11 portable server
profiles including all 24 shutdown schedules. Those runs have no
per-read compiler overlap evidence.

For new captures, use the [parent procedure](../#reproduce), replacing
its module with `$p.capture`. The controls now include the two extra
delays. Save all seven lines. Each native run requires its own fresh
work directory, tree and graph. Reviewer native_build prepared the
pinned compiler inputs from WireLab 180276ac with Blood 0.0.19 and
Rattle 3237c149. The native action graph was audited with 7f7e2271.
Only the Blood checks build and Rattle library theorem supplied load.
No Rattle publication or verdict was part of these stops. The later
Rattle listener change in #270 does not enter this comparison. The
host denied network namespaces. We used exclusive ephemeral ports.

```sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
out=$(mktemp -d)
python -B tools/netns.py python -B -m "$p.capture" "$out" >"$out/controls.jsonl"
python -B -m "$p.replay" "$out/controls.jsonl" --controls
# Set work to a separate prepared directory as above.
status=0
python -B tools/netns.py python -B -m "$p.capture" "$work" --native \
    >"$work/run.jsonl" 2>"$work/build.log" || status=$?
echo "$status" >"$work/status"
python -B -m "$p.replay" "$work/run.jsonl"
```
