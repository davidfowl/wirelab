# Which workers see their first request between quiet samples?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Body size control](../)

The [earlier fixed workload](../) missed the cold 10% growth limit
even with 4 KiB bodies. Does the larger increase from the first quiet
reading to the second coincide with workers handling their first
request? If the increase requires a new worker, it should disappear
when the set of workers stays the same. Count uploads separately.
[Earlier mixed starts](../../../workers/#does-first-use-explain-the-mixed-workload)
grew after all 64 workers had seen requests. Keep those misses.

Use the same three periods, each with three waves of eight uploads,
20 steady GET connections and one control connection. Keep the local
32 MiB admission budget, startup plus 64 MiB peak allowance, progress
checks and original cold denominator. Preserve the full length and
successor checks from RFC 9112 §§6.3 and 9.3. Each upload must have
one echo on its own connection. Each steady worker must handle all
three GETs on its connection. Neither role can exchange workers during
a connection in this listener.

Read counters on the existing quiet connection using `/settle?workers`. Count that
head as well as every credit query and active probe. Do not add a
warmup, new connection or worker barrier. The diagnostic changes
per-head work and the size of the settle response. It cannot identify
which thread owns a page or establish a production memory bound.
