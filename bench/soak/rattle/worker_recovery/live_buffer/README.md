# How much memory can a worker return while uploads still own their buffers?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Earlier turnover](../handoff/) · [Local body budget](../../../../../src/rattle/src/lib.rs#L1122-L1154)

RFC 9112 §6.3 requires the full declared length. Pause each fixed upload
one byte short. Eight grants exhaust 32 MiB of credit before any data
arrives. The first probe must wait until all eight collectors have
actually copied 4 MiB minus one byte apiece. Keep their sockets open.
Twenty independent clients must get their replies. Only then send the
last bytes. Check each checksum and a successor on every original
socket before probing again with all credit restored.

On the same control connection, compare doing nothing with calling
the native allocator once during the pause or once after recovery.
Expect the latter to return more resident memory because the vectors
are no longer live. No worker waits for another at a barrier. Retain
the original peak, cold quiet growth and client progress checks.
