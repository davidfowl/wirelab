# Hand one ready connection to each helper

[Room hints](fanout.md) reached four helpers but yielded zero visits in
both staged bursts. For the same disposable four-watch store, test a
local dispatch policy. Preserve RFC 9112 §9.3.2 ordering by moving the
whole connection, including its buffered input. One owner at a time.

After taking its own guest from a quick batch, the donor tries one
ready guest per target while it still owns the watch. On full or closed,
restore that guest to the top of the same stack before continuing.
An accepted guest belongs to the inbox, then the receiving worker.
Serve it before trying up to seven more pops from the same room. Drain
any remaining inboxes after joining at teardown. No waiting for capacity,
forwarding, new threads or extra connection slots. Keep four one-entry
inboxes, four donors and four helpers. Keep the earlier witness of two
overlapping helper visits for one publication, plus check that accepted
transfers have matching first visits. Retain a missed witness.

This choice can delay a guest behind a busy or descheduled helper.
There is no recall. Test actual dispatch before considering the cost
of moving a larger packet or changing the listener.
