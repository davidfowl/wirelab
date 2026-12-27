# What does one previous request save?

## Rule before measuring

Preserve the raw request target (RFC 9112 §3.2) and the exact trimmed
Host value (RFC 9110 §§5.5 and 7.2) delivered by the existing server.
The handler can keep both strings. A connection may reuse an immutable
string only when all bytes match, including case. Keep at most one
target and one Host through 64 bytes each, never pooled slices. Preserve
validation, projection, authority selection, deadlines and idle release.

The [pinned Kestrel review](../#3-parse-materialize-and-reuse) shows how
matching raw targets and known headers can avoid string decoding on
consecutive requests. It links the implementation and upstream tests.
Try the idea on disposable copies only. Compare repeated inputs with
alternating pairs, varying path and Host separately. Use a distinct
response for each combination. Keep both body sizes and repeat every
server in each of six rounds with the [matched driver](../dated/).
Keep the earlier 10% CPU rule and control spread in at least five
rounds per size for a speed claim. Measure allocation and retained
memory separately. A CPU reversal on changing traffic, a value mismatch
or unknown quiet cost rules out promotion.
