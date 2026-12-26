# Does measuring the deadline delay cancellation?

[Issue #235](https://github.com/davidfowl/wirelab/issues/235) · [Paused writer](../)

## Expected behavior before capture

Use the [mixed shutdown schedule](../#expected-behavior-before-running)
with three 16 MiB writes. Keep the 1,000 ms grace, complete bodies and
written reports for 2 and 3 in order, interrupted writer 1 with a proper
partial prefix (RFC 9112 §8), stop line by 2,000 ms and restart. Keep
any failure and the original portable verdict. Never count a timeout as
a successful restart.

Move the two diagnostic task status reads out of the deadline callback
in a disposable .NET 11 build. Keep its entry timestamp. Read the two
statuses after the listener and reports have joined, before writing
the trace. These later readings cannot reconstruct the earlier status.
Use only the ordinary schedule. A control awaiting Decision.Sampled
before task completion would introduce a circular wait.

Compare against the original placement with the same control hook.
Add a 1,200 ms pause inside the first sample to each as a positive
control. Both should fail the portable stop check. Only the inline
pause should postpone forwarding cancellation beyond 2,000 ms.
The joined pause should leave the listener result on time. With no
pause, check whether moving the reads reduces the interval between
callback entry and forwarding, and whether the reader sees an earlier
stop. Separate reader runnable wait and CPU from server timestamps.
