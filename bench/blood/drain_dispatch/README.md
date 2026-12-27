# Give one returning Blood connection a chance to announce its close

## Expected behavior before measurement

[#303](https://github.com/davidfowl/wirelab/issues/303) uses a strict
local target. [RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)
defines the announced close. Keep [the existing checks](../confirmed_queue/compressed.py)
on eight returning owners and eight queued GETs. Each owner gets its
complete reply and announced EOF. Each arrival must finish in under
one second from connect and support a second GET. Keep the delay at
owner five and both client write-side choices. Compare in both orders.

Start from the [§649](../drain_clock/) rearm build, with separate
confirmation for each vacancy. When a claimed connection is draining,
try deferring one readable idle owner in the watch until the vacancy
can be refilled. Retain its place and original deadline. No worker
sleeps for it. Subsequent reports cannot extend the wait. Keep the
existing handover checks, including the last receive before deciding
to close. Verify that a single waiter does not displace two owners
and that a pipelined request survives. No shipping changes.

A second build may defer up to seven readable owners under a single
750 ms cutoff starting with the first hold. Later arrivals can only
shorten the cutoff. Release one after a drain and check demand anew
at response time. Preserve active work above this prefix and bypass
the hold during abandonment. Expect the same checks with independent
writers, even if the original serial client paces its own sends.
This limits deliberate waiting and does not guarantee dispatch time.

Several independent replies arrived in pairs with the group.
Check one alternative explanation. A worker can take the watch
before its predecessor has even reached the reply decision. Try
allowing up to 10 ms for that seat to return to the table before
releasing another owner. Do not extend the group cutoff or wait on
a worker. A seat observation is a scheduling hint only, never
permission to close. The full reply checks remain mandatory.
