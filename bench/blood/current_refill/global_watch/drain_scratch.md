# Can closing guests share one discard buffer?

RFC 9112 §9.6 and the [local drain policy](../../../../spec/CONNECTIONS.md)
allow a closing guest to hold its seat until peer shutdown or a drain
deadline. In [turnover traces](turnover.md) the time from output
shutdown to vacancy exceeded the interval from vacancy to the accept
call. This includes client work. The local watch and returning workers
already serialize a nonblocking sweep under their table lock.

Try keeping a lazy discard buffer in that table on the disposable
[prefix mirror](prefix_mirror.md) build. Start and finish each receive
with logical length zero outside the call. Do not store received bytes
on the guest or hand the buffer to a worker. Retain at most one 8 KiB
block per watch, including while idle. Keep the 16-read quota, return
to the table on WouldBlock, request another turn on quota exhaustion,
and release the seat only through the original paths. Preserve deadlines,
the two polls and the original publication and wake rules.

Check the actual receive path, capacity growth and retained bytes before
judging the trade. Run the existing public admission and split checks,
including the strict one-second bound. Late final sends still count
as misses. A faster sweep cannot make a previous request arrive sooner
on a fixed schedule.
