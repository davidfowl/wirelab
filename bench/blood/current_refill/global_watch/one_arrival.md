# Can one waiting GET cause two announced closes?

[The executor comparison](client_process.md) recorded three waits with
two closing replies. In two, another handshake already completed before
the second sender attempted its final suffix. To test a **single**
arrival, isolate the point where the [original split driver](../../../../tests/library/idle_slots.py)
connects again after consuming an announced close and EOF.

Local policy for #303. With eight full seats and one arrival, only
one incumbent should announce close, only on its final complete reply
(RFC 9112 §9.6). Require 328 original replies in §9.3.2 order. Require
the waiter's verified GET strictly before one second. Require every
other incumbent to stay through waiter verification. Record each
replacement attempt after all 328 replies **and** waiter verification.
Neither a second close nor a missed deadline is a passing launch.

Keep the ordinary client threads, 40 suffixes, trailing sleeps, eight
workers and the [same example](guard_park.md) at one, two and four
watches in both directions. This is a separate control. Preserve the
original prompt reconnect workload and all of its verdicts.
