# Can one ready peer use a neighbor's idle worker?

In [#373](../rattle_active_skew/) concentrated traffic could use only
two workers out of eight. Test one helper per room on the same
1,000 warmed peers. Expect the concentrated case to improve. Check
the spread case separately because a double wakeup or a failed take
can add CPU and latency even without useful borrowing.

Local policy for this disposable patch only. Keep one worker dedicated
to home. Allow the second to serve one clockwise neighbor's ready event
if the home set has none at poll. Keep registration and all changes
to a connection in its original room. The owning room revalidates the
token, and a stale event confers no rights. Close or seat exactly once.
Use the same worker handover and timeout rules as the [guarded
build](../rattle_claim_expiry/). Retain every failed check.

No shipping code changes. Only the four-room, two-worker-per-room
configuration enables assistance. Compare it with that same allocation
without help, the two-room alternative, stock Rattle and pinned Hyper.
The four-room store keeps its 1,024 ordinary slots, divided equally
for active tests. Repeat the 512-place admission checks unchanged.

## Native controls

The first native theorem rejected an unproved
`poll-n-requires-clause-buffer_1_form`. Dropping the final Lib.antt hunk
recreates this control. The two initialized pollfd records need
two applications of `next_entry` before `no_entries`. With this proof
the native publication equals its verdict byte for byte.

The first [terminal capture](first-write.json) recorded 400 after the
client accidentally sent literal backslashes in its final header. Keep
the failure. With CRLF corrected [the same binary](terminal.json)
checked 512 replies and EOF on 128 sockets. Helpers reported 26
returns to an owner seat and 26 departures. These events cover only
borrowed work and were disabled in timed runs.

All 14 [admission rows](admission.jsonl) passed. Both versions passed
the one-room delay checks with assistance disabled. Both passed the
four-room 0/1/8/65 cases with 512 reuses and the exact closed identities.
At 65 arrivals the helper took 403.792 ms against 343.323 ms without
assistance, both inside one second. No claim of faster admission.
