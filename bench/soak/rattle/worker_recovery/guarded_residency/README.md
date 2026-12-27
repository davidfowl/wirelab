# Which pages remain when Rattle workers go idle?

## Expected behavior before measurement

Local #257 policy on 86f5cf77. After a guest, let a worker try
[one idle return](../idle_return/idle.patch) after 500 ms only
while [another waiter remains counted](../keep_one/guard.patch).
Keep every worker eligible, the ordinary upload path, #276 listener
handover and #297 timeout handling. No barrier in the measured
listener. No changes to the shipping tree.

Use [§640 equal work](../equal_mix/) for both native listeners.
Require the same 2,048 successes per period, eight planned refusals,
credit recovery, ordered reuse, exact upload and response results,
declared close and EOF on reply 100 and two more replies after
reconnect. Keep three cold periods, 10% growth at both later quiet
samples, peak at most startup plus 64 MiB, two-second small GET
limit, per-client progress and clean stop. Compare client scheduling
separately from server CPU and delivery. Require all 64 workers to
serve held callbacks in a separate process.

Expect a smaller quiet footprint with cleanup. Check whether
additional pages on worker stacks could account for later growth
without altering the measured verdicts. Do not use stack-adjusted
readings as a new threshold.
