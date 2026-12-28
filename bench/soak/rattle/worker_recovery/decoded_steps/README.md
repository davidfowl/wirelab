# How much space does a chunked body earn?

For [#257](https://github.com/davidfowl/wirelab/issues/257), use the
decoded content of RFC 9112 §7.1 alone. A chunk header does not predict
the final size. On the disposable guarded 4 MiB path, request 256, 384,
640, 1152, 2176 or 4096 KiB only after receiving strictly more than half
of that capacity. Each step covers the next threshold plus one 64 KiB
direct offer. A 300,000-byte body should finish in 384 KiB, a maximum
body in 4 MiB. Keep smaller uploads and the fixed-length policy unchanged.

Reject a capacity above max(8, 2n − 1) for a nonempty completed body or
a nonzero empty capacity. Preserve the [previous edge cases](../chunk_stage/),
transient peak checks, 10% quiet growth limit, absolute plan, public
credit, checksum, successor, reuse and progress checks. A passing capacity
check alone cannot predict RSS or prove that a worker recovers.
