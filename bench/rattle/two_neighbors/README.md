# Can one busy room use four of eight workers?

In [#379](../local_probe/), concentrating 100 active clients on a
single Rattle watch put at most three workers in reach. Try a
second adjacent helper with no change to the eight-worker pool.
Expect the extra capacity to help a busy room. Check for extra
wakes and costs when the same active clients are spread out.

A room keeps one dedicated worker. Its other worker can serve one
ready visit from either neighbor. Prefer a ready home set, then
clockwise, then counterclockwise. Local identities stay 0 and 1.
The owner uses identity 2 for the incoming clockwise visit and 3
for the incoming counterclockwise visit. A check earns another
direct home check only on a successful local guest take. Neither a
probe nor a multi-set wait may advertise a spare worker.

Keep every socket in its original registration. Keep its deadlines,
guarded admission, handover, claim expiry and queue bounds. No
shipping changes.
