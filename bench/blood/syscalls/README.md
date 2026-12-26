# Which calls do the stores make on reused connections?

Local rule for [#297](https://github.com/davidfowl/wirelab/issues/297).
Count Linux system call **entries** from the server and its workers during
exactly 200 verified GETs. Use the scale client's four senders, FIFO of
open connections, path, status, length and byte checks. Reject a reconnect.
Exclude startup, PUT, warmup, client calls and teardown. A wait that started
before the window does not count, even when it wakes inside the window.
A wait started inside counts once, even when it returns later.

Expect one or more successful reads and sends per GET on these non-pipelined
connections. Check whether Blood makes extra calls compared with native
Rattle and whether more calls actually predict the known CPU ordering.
Tracing changes scheduling. These are diagnostic counts, never timings.
