# What if the owner was already idle when another reply made room?

On a full eight-place Blood listener, keep the oldest eligible
peer, both checks and the last poll. [Earlier traces](../) placed
four missed attempts after a replacement but could not date
retirement. On a disposable watcher, bracket the poll and removal
without writing events between them. Keep client scheduling,
successful local writes and whole replies separate.

Compare today's rule, [the earlier guarded wait](../../watch/)
and an extension. Only if another reply made room during this
idle period, allow at least 600 ms from idle start and at least
400 ms from that move before an ordinary idle selection. The latter
is one full long pause of the existing fixed-work client. For one
move the remaining protection can never exceed 600 ms. Repeated
moves can extend it again.

Make a client wait 500 ms before handing over. Its oldest remaining
peer will attempt reuse at 850 ms from its first response. Expect
the first two rules to retire the peer early. The candidate should
cover this return without delaying the second waiter beyond the
original strict one-second deadline. Check no return, no progress,
a paused sender and a return deliberately too late. Keep every miss.
