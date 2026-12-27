# Can a parked upload keep its own reader?

## Expected behavior before measurement

Start from the [staged request-body collector and guarded idle return](../fixed_stage/).
The current socket link drops an empty 8 KiB reader on every park and
allocates another when the next worker resumes it. Keep that reader only
when an admitted, partially collected body already owns at least twice
its capacity. No cross-socket transfer. An unread suffix must always
travel with the connection. Empty readers on incomplete heads, queued
replies and idle requests still drop immediately.

For RFC 9112 §§6.3, 7.1 and 9.3 preserve request framing, the complete
ordered suffix on reuse and all credit until the final reply. Keep the
same window, admission, deadlines and shutdown. Expect fewer repeated
allocations across mid-body parks at a cost of holding memory until the
next visit. The diagnostic changes only server code in a disposable
native tree. Use the original adapter, held controls and fixed, tiny,
partial and mixed checks. Preserve startup plus 64 MiB, 10% quiet growth,
all errors, progress and two-second GET limits. Reject on any miss.
