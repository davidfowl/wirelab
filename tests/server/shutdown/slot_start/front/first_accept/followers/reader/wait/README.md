# What changes when the client is waiting before launch?

[Issue #234](https://github.com/davidfowl/wirelab/issues/234) · [Reader clocks](../)

## Expected behavior before capture

Keep the local ownership rule from #233. Register all 128 slots before
publication. Reuse both [listener builds](../../variant.py) unchanged.
A complete front reply means the exact status, Date, length and two
octets, with the same checks on every follower and EOF (RFC 9112 §6.3).

Compare the original order, which sends the launch signal before
calling receive, with a helper that sends it only after the front
reader enters its blocking receive and Linux reports it sleeping.
Keep one and 128 prequeued GETs, the original masks, five warmups and
25 measured launches in every process per queue. Alternate which
reader runs first. Time server launch, acceptance and dispatch
separately from observing a complete reply. Keep the same two-control
spread test for the experimental owner yield.

Expect zero late receive entries with the waiting reader. This can
remove a late entry as a cause of delay. The reader can still wait
for CPU after a reply arrives. Charge the helper to the client.
Require the helper observation on every waiting launch. Keep the
original direct thread and scheduler checks, including infeasible
counter sums and prior failures. A fast first accept alone does
not justify a listener change.
