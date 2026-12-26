# What if the first worker gets a head start?

[Issue #234](https://github.com/davidfowl/wirelab/issues/234) ·
[First socket handoff](../handoff/)

Keep the [local launch contract](../../../../../../../spec/SHUTDOWN.md#when-is-a-listener-ready).
Register every slot and own their aggregate before any worker can
accept. Setup failure must refuse both groups, join every registered
worker and give the borrowed backlog and original error back to the
host. Keep application code and retry timers off the launcher's stack.

In the [previous experiment](../handoff/) the first worker could
accept immediately but yielded before serving. Meanwhile the launcher
released up to 127 competitors. In a disposable build, have the owner
also yield once between committing success for the first worker and
broadcasting that decision. It must resume without waiting for an
accept, handler or timer. Even if stop wins during that interval,
publish the same decision to the remaining workers. On setup failure
release both groups directly as before.

Expect the first worker to resume before the broadcast more often.
Neither the scheduler nor this design guarantees a head start. Judge
the result by arrival of a complete checked reply and by last dispatch.
Use two shipping controls per candidate in rotating order with both
reader placements, one and 128 queued GETs, five warmups and 25 measured
launches per queue size. Preserve process spread, tails, CPU and managed
allocations. Keep the shipping gate unless improvement repeats without
losing progress or ownership.
