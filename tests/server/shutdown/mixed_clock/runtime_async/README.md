# When does the next report become visible during a body read?

[Issue #235](https://github.com/davidfowl/wirelab/issues/235) · [Earlier samples after EOF](../decision/affinity/)

## Expected behavior before capture

Keep the portable mixed shutdown policy. Pause three 16 MiB writers,
resume 2 then 3 and require their complete bodies, EOF and matching
`written` lines in order within the shared 1,000 ms. Writer 1 must have
an incomplete fixed-length body (RFC 9112 §8). Keep the original stop
allowance of 2,000 ms total and the restart check. Preserve failures.

Use the unmodified .NET 11 Release host. Pair the existing post-EOF
pipe sample with a run that also samples during the read. Alternate the
order within each phase and place either the reader or server on the CPU
shared with native Rattle and Blood builds. Require both compiler tick
counts to advance around each loaded read. Keep controls before and
after both builds. This is a bounded shutdown diagnostic.

Check for a queued line **before** the client has finished reading.
Sample without consuming bytes at the first read reaching 8, 15, 15.75
and 16 MiB, and at socket EOF. The portable reader still checks every
byte and reads the control pipe only after EOF. Counts must never
decrease during a reader's window. Any positive count bounds publication
of the first byte. Attribute a complete line only retrospectively, using
its actual length including LF and the line later consumed. Preserve
reader CPU and runnable wait separately from evidence of publication.
EOF alone cannot identify which report arrived or when.
