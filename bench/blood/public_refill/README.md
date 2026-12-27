# Does the guarded refill survive the public Blood adapters?

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) permits
asynchronous close. [WireLab's policy](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
limits which idle peers can be retired. Before changing the listener, require
the [guarded refill](../return_seat/) to preserve the public example, store,
admission and session checks. Test default limits separately from explicit
capacity. Require progress during paused work and reuse of active connections.

Keep the one-second burst target. Two 35 ms delays per observation cycle
should still be visible as a miss with eight arrivals. Check that the
delay actually occurs in the watcher, independently of client timing.
No delayed binary can count towards ordinary performance.
