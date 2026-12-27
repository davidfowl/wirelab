# Can cold GETs alone grow the native listener?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) · [Previous one-byte and large bursts](../shared_stage/)

## Expectation before measurement

A short GET has no upload. On the ordinary native Rattle adapter it
must return its exact marker with a length (RFC 9112 §6.3), and a
second request on the same connection must work in order (§9.3).
Preserve the existing 64 workers, 32 MiB credit, 10% quiet growth,
startup plus 64 MiB peak, two-second small request limit and clean
shutdown. Keep all historical misses. A larger first quiet reading
can make the ratio pass even when the listener retains more memory.

Repeat cold starts with three fixed-count periods on the same
executable, switching between the existing 20 × 16 marker GETs on
reused and fresh sockets. Keep the one-byte upload control. Check
how much first use of previously idle threads coincides with new
minor faults and additional resident pages after traffic. Record
server CPU and progress separately from client CPU and scheduling.
Do not warm up the listener, change the allocator or run sustained
load. This diagnostic cannot qualify the release.

A scratch calibration on one new connection saw 36 incoming GET
bytes and one non-main task's Linux `rchar` increase by exactly 36.
Check all bytes per period on the unchanged driver, including
readiness, quiet and settlement probes. Require stable task IDs
and start times during each process, then retain only positions,
counts and mapping totals. Predict 2,052 KiB additional unnamed
`nh` virtual size per first reader as in the
[earlier mapping test](../live_buffer/body_size/workers/maps/).
Expect additional faults from repeat readers even at constant
virtual size. These are diagnostics, never discounts on growth.
