# Does keeping a poll record across idle returns avoid a larger mapping?

Expected local behavior for #257. A worker with no guest still
uses its original stack record. After the first guest, reuse a
single 12-byte event record across waits. Test whether a live
small allocation can keep an ordinary heap segment useful across
idle returns and reduce later huge-page residency. The control
keeps the same record on the stack throughout.

Keep every guard, timeout, wire rule and ownership check, 64 workers,
the 32 MiB credit, cold 10% growth and startup plus 64 MiB peak checks,
progress, shutdown and all earlier misses. No warmup, forced return
or system policy change. Preserve both absolute and relative RSS
since a larger baseline can hide later growth. These patches run
only in archived copies of the listener.

Use the unchanged [gate comparison](../active_return/capture.py)
and reverse the same order. Its archived label `both` now identifies
the stack control and `hot` the persistent record. **Both** use the
same gated library at 5da678dc, including the keeper correction in
da78d377. The separate `hold` adapter also uses the persistent record.
No earlier executable or result substitutes for a new trial.
