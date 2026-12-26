# Can one worker take the first connection before the others wake?

[Issue #234](https://github.com/davidfowl/wirelab/issues/234) · [Local launch policy](../../../../../../spec/SHUTDOWN.md#when-is-a-listener-ready)

The first queued GET waits for the .NET listener to register all
workers and own their aggregate before it can issue even one accept.
The [separate client](../PLACEMENT.md) measured a delay before that
first attempt. Splitting the workers into [groups of eight](../groups/)
still left the first attempt behind a queued continuation.

In this disposable build the launcher gives worker zero a separate
signal that permits inline continuation. On success the worker may
start its first accept immediately. It must yield before serving the
socket or calling the host timer for a retry. All other workers use
the ordinary asynchronous signal. The launcher publishes both decisions
even if stop races the first one. Failure must preserve the borrowed
backlog, join the registered workers and return the original error.

Expect earlier first acceptance. The change only helps a client if the
checked front reply improves without delaying the last handler. Use the
existing three-process rule, both placements, both queue sizes and the
same warmups, tails, CPU and allocation counts. Keep the shipping gate
unless the improvement repeats and the startup controls pass.
