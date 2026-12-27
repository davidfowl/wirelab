# Can a shared mapping replace worker-local staging?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Previous collector](../parked_collect/)

## Expected behavior before measurement

Keep the ordinary owning handler, RFC 9112 §§6.3 and 7.1 fixed
and chunked decoding, §9.3 sequential reuse, the 8 KiB reader
and the existing shared body charge through the last reply.
No new cache, release, barrier or wait. After 32 KiB of accepted
input and only for larger grants, reserve at most the space in
one 512 KiB shared heap mapping. Use the complete charge once
that stage fills. A read that parks before accepting any more
data must never grow this vector.

Keep the original cold 10% growth, startup plus 64 MiB peak,
64 workers, 32 MiB budget, 4 MiB route limit, tiny, partial and
mixed work, deadlines, per-client progress, CPU and latency.
Preserve earlier misses and withhold promotion on any miss.
