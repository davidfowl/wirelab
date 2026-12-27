# Who guards the first handoff?

Expected before measurement for [#303](https://github.com/davidfowl/wirelab/issues/303).
In [§674](../drain_refill/) one worker reached its return before
the earlier sender. Only six reports joined and the last client
waited 1,263 ms. The [single-claim rule](../../../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first)
prevents testing two deliberate simultaneous close claims. The same
queued peer can make two polls readable. Keep the single claim, final
read, entire 100 ms drain and 750 ms group limit.

Instead, pause the first returning worker for 35 ms after handing
off the watch and before service. Predict a second worker can start
first on [§665](../drain_events/). Let the watch mark the place of
an ordinary returning owner for up to 100 ms before handing off.
While it is absent, allow an eligible successor to join the existing
FIFO. Expect it to wait through publication and the first drain.
The marker authorizes no close. Recheck demand at each reply.

Keep the unmodified independent writers, both phases and orders,
ordinary and timestamped builds, serial sends, and single-waiter
and reuse controls. Require every returning owner to get a complete
response, [announced close](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)
and EOF. Every queued client must get its verified response under
one second from connect and a second successful GET. Retain the
strict owner time bound too. These are local targets. The experiment
changes only disposable Blood listeners.
