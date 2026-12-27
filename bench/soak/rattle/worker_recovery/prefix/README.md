# Can two shared prefixes avoid worker-local growth?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Previous compact trial](../compact/) · [Borrowed full bodies](../pool/)

## Decision before measurement

Keep the application API that owns each request. Preserve RFC 9112
§§6.3, 7.1 and 9.3 body framing and successor checks, admission before
Continue, one grant through all pauses and output, the 10% quiet
growth check, both peak allowances, each GET deadline and client
progress. Compare exactly the same prefix allocation strategy with
zero or two idle slots. Keep fixed and tiny cases as controls.
Any miss leaves the change experimental.

Only a chunked upload charged 4 MiB can use a staging vector.
Wait for actual bytes past 8 KiB. Try to pop one empty vector from
the shared budget, with a single nonblocking lock attempt. On any
miss allocate outside the lock. Park the vector with its connection.
Copy a completed medium body to an exact owned vector or promote
to the final charge on actual overflow of the 258,048-byte stage.
Only then clear and try to return the prefix before dispatch. A
contended or full cache discards the vector. No worker waits for
another worker to finish a body. Allocation and copies still cost
time. Compare hit counts, conditional storage bounds and actual
resident memory separately.
