# What if the returning worker is late?

Expected before measurement for [#303](https://github.com/davidfowl/wirelab/issues/303).
Keep the [§661 FIFO](../drain_budget/), confirmed handovers, per-owner
deadlines and final read. Keep all local tests. Every returning owner
gets a verified reply, announced close and EOF within one second.
Every new connection gets a verified reply in strictly less than
one second from connect attempt and must answer another GET.
[RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)
describes the announcement. The timing targets are ours.

After the first of seven held owners hands off the watch, delay only
that worker by 35 ms before service. Its seat should be absent.
The old 10 ms marker can expire before the previous worker publishes.
Predict that the next held return can overtake it. Expect a watcher
that still checks the seat until the common cutoff to prevent that
early release. Revisit at most 10 ms later, never extending the cutoff.
Keep the original no-wait cases including a vacancy, stop and handback.
This cannot guarantee that a worker returns or that all deadlines hold.

Compare traced and ordinary builds with the same intervention and
without it. Link the release, worker, drain, vacancy and next admission
to the client clocks on each traced run. No change to shipping sources.
