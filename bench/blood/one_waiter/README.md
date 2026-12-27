# How many idle connections should one waiter cost?

RFC 9112 [§9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
allows asynchronous closure. Under [WireLab policy](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
retiring an idle owner requires both a full listener and another client
waiting. For #303 test whether one persistent new client displaces exactly
one idle owner, even if the per-turn budget allows two or more.

Keep the one-second deadline from before connect to a complete reply.
Verify another GET on every surviving and newly admitted connection.
With no waiters expect no losses. Compare eight and sixteen slots, with
one and two waiters, in both orders. At eight a single retirement spends
the entire budget. At sixteen only the guarded refill should stop after
one when the queue empties. The [final-check omission](../public_refill/veto.py)
previously passed the eight-place public tests. Keep its failures, the
original listener's results and the [previous timing misses](../public_refill/).
Exercise the existing five handover changes without changing their oracles.
