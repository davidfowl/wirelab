# Where did the time between acceptance and session entry go?

[Issue #234](https://github.com/davidfowl/wirelab/issues/234) · [Previous candidate](../)

Keep the [local launch contract](../../../../../../../spec/SHUTDOWN.md#when-is-a-listener-ready).
Every slot must register and the launcher must own the group before
publishing success. A synchronous accept must never run a handler or
a retry timer on the launcher's stack. Check the same two shipping
controls and first-accept candidate on one and 128 prequeued GETs.

The candidate lets worker zero accept on the launcher and yield before
serving. Timestamp just before and just after that await on the slot
that actually handles the front request. Save the launching and resuming
thread identities. The interval includes scheduling and preemption.
It cannot identify exactly when the thread pool enqueued the work.

Expect the yield to account for most of the candidate's delay between
acceptance and session entry. Separate work on either side, and keep
reader wakeup, response receipt, last dispatch, CPU and managed allocation
visible. An earlier accept alone gives no reason to change the listener.
