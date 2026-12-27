# Can a new client get a last reply first?

RFC 9112 §9.6 permits a server to announce closure. Our
[local handover policy](../../../../../../../../../../../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first)
asks even the first reply to make room when a connection has held
a place for at least 100 ms, the listener remains full, more clients
wait, no further input arrived and the worker wins the claim.
The [burst check](../) has a stricter goal. Every new client must
receive a complete response in under one second and get another on
the same connection. Keep both requirements, including the earlier
16/3 failure.

## Prediction

Start with 16 settled connections. Three new clients each send a GET.
Two places can turn over on the first scan. Pause the watch for 130 ms
either just before or just after the first acceptance. Only the latter
counts toward service time. If the queued third arrival persists when
the first worker decides, the first connection can get a last reply.
A 30 ms pause or no third arrival should keep the connection. Try
dispatching a newly readable refill directly to a worker before the
same pause. Keep the 100 ms rule, 50 ms confirmation, final input
check and claim unchanged. Reverse the order for the second block.
