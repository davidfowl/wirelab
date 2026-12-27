# Does room in TCP free a Blood worker?

## Expectation before measuring

Follow [the six-reader experiment](../PRESSURE.md) through the public
Blood listener. The local requirement for this comparison is that a
stateless GET on a separate warm connection completes within 200 ms of
sending, while readers remain paused. This is a diagnostic window,
not an existing release gate. In every arm require the original body
on each connection, then a successful successor there, consistent with
[RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3)
and [§9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3).

[ServerOptions](../../../../../../src/blood/listener.blood) defaults
to eight workers. I expect seven paused 1 MiB responses to leave a worker
available and eight to delay a ninth response. A 4 KiB response should
fit comfortably in the default transmit queue. Compare an inherited
listener with no overrides to one requesting a 2 MiB send buffer, using
the same executable. With room for the whole 1 MiB response I expect
service to resume even with eight readers paused. At 4 MiB per response
I expect to lose that advantage. This moves pending output into TCP
and might cost more CPU or memory. It does not change the worker count,
deadlines or the CPU target in [#297](https://github.com/davidfowl/wirelab/issues/297).
