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
