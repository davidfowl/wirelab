# Can two reports bypass one close claim in one poll?

Expected before measuring [#303](https://github.com/davidfowl/wirelab/issues/303).
[§677](../drain_overlap/) protects a second return after the first
worker hands off the watch. If the poll already has both reports,
the watch can give both to workers before anyone announces a close.
Record the poll and its iteration order. Require evidence that at
least two owners were actually collected together before using the
result to judge that case. Keep all outcomes.

Try marking the first eligible owner when collecting it. Keep it on
top of the due stack and insert each further eligible report at the
bottom. Preserve ordinary work, the seven held entries limit, the
750 ms cutoff, all reply-time checks, single claim and 100 ms drain.
Compare both normal dispatch and a one-job limit at collection.
Keep the watchdog's zero limit. Test ordinary schedules too.

The [local policy](../../../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first)
requires a queued client before warning an owner. In the eight-for-eight
fixture, require all eight complete owner replies, announced closes
and EOF under one second per attempt. Require a verified reply in
under one second from each connect and successful second GETs.
[RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)
covers closing. The timing bounds are local. Only disposable native
Blood listeners change here.
