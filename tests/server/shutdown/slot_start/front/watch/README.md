# Where does the first queued GET wait on Linux?

## Expectation before measurement

Keep [listener registration and ownership](../../../../../../spec/SHUTDOWN.md)
and the [cold driver](../cold/). Each fresh 128-slot process must
dispatch all queued requests exactly once and return the expected
HTTP/1.1 200 response, Date, two payload bytes and EOF (RFC 9112 §6.3).
The front request is the one with Host head. Its slot must observe
accept, stream setup and session entry in that order before its handler.
The local startup budget in [#234](https://github.com/davidfowl/wirelab/issues/234)
remains open.

Compare the default Linux watch against each of two alternatives on
disposable copies. The portable switch selects NetworkStream. Preparing
the shared watch before offering the listener might reduce first-client
wait by moving initialization earlier. Count that work from spawn.
Require the front slot to confirm the actual transport. Keep server CPU
and last handler separate from client CPU and reader scheduling.
Use the existing six rotated triples of five fresh processes per arm,
both reader placements and queues of one and 128. Omit empty queues
because there is no front slot. Require each difference against both
controls to exceed their spread. Retain the shipping choice unless
first reply improves repeatedly without shifting work to startup or
delaying the last handler. This is a startup test, not sustained load.
