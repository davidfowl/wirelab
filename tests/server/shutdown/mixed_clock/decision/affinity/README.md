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
