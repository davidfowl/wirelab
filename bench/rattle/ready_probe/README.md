# Is a second wait useful when the home room stays busy?

In [#374](../../scale/rattle_ready_helper/) a worker can wait for
home or one neighboring room. After every guest visit the eligible
worker polls both sets and tries a nonblocking epoll wait. Multiple
workers may wake and only one can take a given ready guest.

Local policy for this non-shipping comparison. A successful home or
neighbor guest take earns **one** nonblocking home check before the
next dual poll. An empty check, stale token or control event earns
none. A successful probe can earn a new one. Never advertise an
immediate probe as a spare. Keep local priority and the original
owner's generation, slot, guard and absolute deadlines. Keep the
post-listener home wait unchanged. This does not preempt ongoing
visits or guarantee service to a neighbor under steady home demand.

Expect fewer dual polls on busy home rooms and possibly wasted
checks after borrowing from a busy neighbor. Count these separately
outside timed work. Then compare the pinned reserve, the four-room
guard with no borrowing, stock Rattle and Hyper against the new
native store without diagnostic marks. Keep the 1,000 warmed peers,
100 active, 20 waves, 1,024 slots and eight Rattle workers from #373.
Recheck 512-slot admission separately and keep every miss.
