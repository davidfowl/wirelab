# Does halving each worker visit's read buffer reduce quiet growth?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Previous partial and tiny misses](../prefix/)

## Expectation before testing

Change only the 8 KiB socket reader to 4 KiB at the start of a
listener visit. Retain the ordinary collector, the 8 KiB direct read
threshold and all public settings. Keep the 64 workers, 32 MiB admission
budget, 4 MiB request limit and the original one-byte, partial and
mixed traffic schedules. No warmup, forced release or extra quiet time.
Preserve the 10% quiet growth and startup plus 64 MiB peak limits,
all deadlines, refusals, errors and per-client progress checks.
Report CPU, client scheduling and GET p99 separately.

RFC 9112 §§2.2, 6.3, 7.1 and 9.3 require that the extra refills
preserve complete request lines, fields, body framing and successor
requests. Exercise valid lines and bodies across both refill sizes.
Keep the credit on paused uploads through completion, even when
another worker resumes the request. Reject promotion on any miss.
