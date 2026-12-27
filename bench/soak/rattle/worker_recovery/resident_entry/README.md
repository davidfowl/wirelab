# Can an upload leave its worker heap when it leaves the worker?

Expected behavior for [#257](https://github.com/davidfowl/wirelab/issues/257).
Compare the shipping listener after the [shutdown handoff fix](../../../../../tests/server/shutdown/quiet/transfer/)
with an isolated implementation. Start with the [shared stage and
guarded idle return](../shared_idle/). When a large upload pauses
with two to four reader widths already accepted, grow a still-local
body into the first mapped class exactly once, before publishing
the paused state. A different worker may finish the upload. The
original worker must remain able to return unused local pages.
No reservation on an empty upload. Do not change a body already
in a mapped class, small grants, or a request that never pauses.

RFC 9112 §§6.3, 7.1 and 9.3 require accurate message boundaries
and ordered reuse. Keep accepted bytes, remaining budget and parser
state together. Hold one admission charge until the response completes
or the request ends. Preserve the 16× payload capacity bound at the
4 MiB benchmark limit, with an eight-byte minimum allocation. Keep
the earlier local and mapped direct read boundaries.

Use all 64 workers, unmodified cold inputs, no extra settlement or
warmup, 32 MiB credit, first quiet sample plus 10%, startup plus
64 MiB peak, two-second small GET limit and per-client progress.
Reject on any miss. Compare both orders. Include short uploads that
cannot use the new branch, and a separate forced pause that can.
Leave the shipping listener, #323 sources and toolchain untouched.
