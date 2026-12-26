# How much of the first reply interval could the reader spend waiting for CPU?

[Issue #234](https://github.com/davidfowl/wirelab/issues/234) · [Earlier write estimates](../cost/)

Keep the [listener contract](../../../../../../../../spec/SHUTDOWN.md#when-is-a-listener-ready)
and the original whole-response and last-handler checks. The server's
first write may resume after the reader has already seen the full reply.
Measure time spent runnable and CPU used by the reader around receipt.
Keep the two reader placements and report probe cost. Expect that
charging the entire time after write start to the server can overstate
server work. Counters spanning both sides of write start can bound a
contribution under clock assumptions. They cannot locate individual
descheduling events. Preserve any inconsistent samples.

## Follow-up before repeating

In the first comparison the sum of execution and runnable time from
`/proc/thread-self/schedstat` exceeded the entire outer sampling
window in 588 of 900 full-queue launches. Keep these rows. Test whether
reading `thread_time_ns()` on the same thread inside the same pair of
brackets reduces this count. Keep both readings. A fitting sum alone
cannot show that runnable time accrued within this window.
