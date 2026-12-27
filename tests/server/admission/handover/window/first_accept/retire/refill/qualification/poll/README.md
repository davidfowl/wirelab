# Does work before the poll count twice?

## Expected behavior before measurement

Start from the [full workspace trial](../). Keep the local protections
for asynchronous close (RFC 9112 §9.5). With eight idle owners and
eight queued GETs, each of the eight replies must finish in less than
one second from its own connection attempt. Retire only the eligible
oldest owner per turn. Keep both polls, the 50 ms grace, the 100 ms
turn interval and every successor check.

A relative wait should cover the **remaining** time to an absolute
deadline. The generated watcher already samples the clock again after
checking for a vacancy and refreshing the table deadline. As a
control, delete **only** that second clock read. Keep the deadline
refresh. The shipping watcher and this disposable one differ.
Expect work during the first scan to reduce the requested
wait by up to that wait, leaving an infinite wait unchanged. Ask the
watcher to wait 35 ms after the first positive scan as a control. If the
poll runs to timeout the old clock can add this work on every turn.
Readiness can interrupt a poll. The arithmetic guarantees neither
an actual wake nor a reply. Keep the ordinary eight-place burst,
the held case, both orders and all earlier failures.
