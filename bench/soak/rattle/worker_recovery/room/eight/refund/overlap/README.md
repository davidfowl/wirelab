# Does cleanup depend on which upload ends last?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Last refund](../)

## Expected behavior before measurement

The [local admission policy](../../../../../../../../src/rattle/src/lib.rs)
charges the full 4 MiB limit for a chunked request before Continue, even
when its eventual body is one byte. RFC 9110 §10.1.1 governs Expect.
Require a successful length and checksum for every upload followed by a
distinct successful GET on that socket (RFC 9112 §§6.3 and 9.3).

Grant a one-byte chunked upload and six full uploads. Leave the tiny
body pending. Finish the six, including their successors and 20
independent GETs, then grant one more full upload. With the final pair
outstanding, finish one and check its successor before sending the other
body. Swap only that order. Expect 4, 28, 24, 28 and 32 MiB free in
sequence. A spare worker must always be able to answer these probes.

Compare the ordinary native build with the same capped diagnostic
disabled and enabled. The [guard](../refund.patch) tests the length on
the refund restoring full credit. Expect one call per wave with the
full upload last, zero with the tiny upload last, even though both
orders transfer the same bytes. Expect lower retained memory only when
cleanup runs. Check the CPU and GET cost separately.

Keep three periods of three waves, checksums that change between waves,
eight workers, fixed and chunked full bodies, persistent connections
within each period and 324 counted replies per process. Keep the 10%
cold growth limit, startup plus 36 and 64 MiB peaks, two-second GET
limit and original server timeouts. At most seven grants overlap here.
This test does not replace the eight simultaneous upload checks.
