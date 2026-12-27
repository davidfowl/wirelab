# Can a smaller set of idle waiters avoid later worker heap growth?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) · [Cold GET control](../cold_get/)

## Plan before measurement

Keep 64 workers, all connection and credit limits, no warmup, the
cold 10% growth and startup plus 64 MiB peak limits. Preserve all
earlier failures, client and server clocks, reply checks, progress,
deadlines and drain. No change to framing, ordering or ownership.
A worker may block. An idle worker must still be able to receive
the next event, even when 63 other workers are busy.

In a disposable copy, limit entry to the shared epoll wait to indices
below busy + 2. Admit a further index on every event that takes a
worker away. Already waiting workers can still take events. Wake all
sleepers at final shutdown. Count only genuine event waiters as free
for the existing reader and writer patience checks. Compare cold
reused and fresh GETs and the one-byte upload control on the same
driver. Reject any loss of availability or missed limit. Leave
shipping code untouched.
