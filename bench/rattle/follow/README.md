# Can one helper finish two borrowed visits per turn?

[The second helper](../two_neighbors/) increased represented wait
calls. Use [#379](../local_probe/) with one neighbor. A successful
borrowed guest visit earns exactly one zero-time check of that
same owner's set. Spend it before checking, even on empty or stale
returns. Never earn another from that check. This can save a poll
when the neighbor stays busy. With little work it can cost an extra
epoll_wait.

Home wins simultaneous readiness on every full poll. Between
those polls a helper may perform one extra remote check without
observing new home readiness. At most two borrowed attempts can
precede the next home check. This limits visits, not time or the
number of pipelined requests. Retain a dedicated home worker, the
owner's generation check and deadline, terminal and promotion
rules, and conservative spare accounting. Keep admission and
active checks unchanged. This is a disposable native experiment.
