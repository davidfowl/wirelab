# Do smaller intermediate vectors explain the remaining growth?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Probe order and limits](../)

RFC 9112 §6.3 requires the entire declared body. For the local buffered
handler, charge the same length at admission and buy that many slots
only on the first positive fixed slice. Keep growing chunked bodies on
demand. A GET or a body with no payload must make no new reservation.
The handler must receive the same bytes and return all credit.

Compare the original probe with that one change in alternating order,
on fresh processes. Hold back the last byte as before. Expect exactly
32 MiB of slots during the pause. If temporary vectors explain the
growth after the final buffer is returned, the new build should stay
within 10% between quiet readings even when the control worker releases
memory after every wave. Keep cold measurements, the 64 MiB peak
allowance and the original response deadlines.
