# When can the oldest idle client first make room?

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
permits an idle close. [WireLab policy](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
and [#303](https://github.com/davidfowl/wirelab/issues/303) are stricter.
Preserve the idle protection, the two demand checks at least 50 ms
apart, the last readiness check and the oldest eligible choice.
Verify a complete new response within one second and another GET
on every connection that should have survived.

The [paired timer](../../../tests/server/admission/handover/window/first_accept/retire/refill/qualification/wakeup/pair/)
can shorten the gap after a successful replacement. What about
the **first** replacement? If a full watcher checks when the oldest
client has been idle for 90 ms, a 100 ms retry adds 90 ms beyond
the age threshold. Try waking in 10 ms to check again. This
timer gives no permission to close a connection.

Compare both orders with recent and settled owners, one and eight
arrivals and a returning owner. Keep the one-second deadline, every
miss and the client and server costs separately. A recent idle owner
can be about to write. Reject the change on lost reuse or extra
displacements, even if a queued GET arrives sooner.
