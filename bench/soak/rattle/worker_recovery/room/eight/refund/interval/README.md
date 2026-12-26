# How long can full uploads postpone cleanup?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Previous bit](../carry/)

## Expected behavior before capture

The local 32 MiB budget admits eight maximum 4 MiB charges. In the
disposable adapter request one cleanup per eight successful full-body
refunds, or on restoration of full credit with outstanding full-body
refunds. A grant never clears the count. A tiny chunked body reserves
4 MiB but contributes nothing to the count. Do not wait for another
handler or make any observable call inside the retrying atomic update.

Run a finite three-wave comparison with eight workers. In each wave
hold one tiny upload across six concurrent full uploads, 20 independent
GETs and another full upload. Before returning the tiny charge,
reserve the next wave's tiny request on the extra socket. Omit that
grant only in wave three. Require Continue before each body (RFC 9110
§10.1.1), the correct length and changing checksum, then a distinct
GET on each reused upload socket (RFC 9112 §§6.3 and 9.3).

Expect 4, 28, 24, 28, 24 and 28 MiB free, ending instead with 28
and 32 MiB in wave three. The earlier bit should select cleanup only
at the end of each period. Expect the counter to select it on full
refunds 8 and 16, then on the last tiny refund after 21 full bodies.
Compare retention before final restoration and after traffic with the
ordinary native build and the bit. Keep three periods, both fixed and
chunked full uploads, the 10% quiet growth check, startup plus 36 and
64 MiB peaks and two-second GET bound. Report server CPU, driver
execution and driver runnable wait separately. Reject any policy that
trades a lower quiet footprint for broken progress.
