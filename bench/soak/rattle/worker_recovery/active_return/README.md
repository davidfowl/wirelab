# Can the same workers serve successive bursts?

Local #257 policy. Keep 64 workers available to blocked work and
give any worker with a pending return access to the guarded wait.
Gate only entries without a pending return, admitting indices below
busy + 2. Retain all cold growth, peak, credit, response and steady
progress checks. Compare with the same guarded shared stage without
the gate. The barrier variant must admit a full pool before any
handler leaves. Neither candidate changes the installed server.
