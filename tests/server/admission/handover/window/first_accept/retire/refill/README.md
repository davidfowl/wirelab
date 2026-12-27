# Can the delayed return and a full queue both succeed?

Keep all [previous misses](../). Use one disposable Blood watcher
with the 400 ms wait after a handover during idle, the existing
600 ms floor, and the [guarded refill cadence](../../../watch/batch/qualification/parked/cadence/).
Require the 850 ms return to receive an announced reply. Expect
the new waiter before one second. With a persistent queue and no
handover, after each eligible vacancy immediately accept at most
one replacement before looking again. Aim for eight replacements
in eight places, and for one or 65 in 512 places. Demand **every**
first reply in under one second, exactly as many originals closed
as arrivals, oldest first, and a successful successor on each
survivor and newcomer. Test full, partial and silent first requests
in the 16/3 schedule. Check native idle order on a separate build.
