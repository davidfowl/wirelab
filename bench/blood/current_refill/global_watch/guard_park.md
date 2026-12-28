# Does the watchdog need to poll an empty handoff?

In the [split traces](wake_budget.md) the first 39 exchanges have
long gaps while clients pause. At four watches the watchdog in each
room may keep scheduling one-millisecond timers even after a worker
has taken back its watch. Try removing just those idle ticks in
the disposable [prefix mirror](prefix_mirror.md) adapter.

Local policy for #303. A zero stamp requires no timer. Announce
sleep, recheck the stamp and shutdown flag, then wait for the
existing wake if both are clear. Publication with a nonzero stamp
and watch closure must still wake a sleeper. A nonzero stamp keeps
its one-millisecond watchdog interval, offer and takeover rules.
Keep admission checks at one, two and four watches, eight workers, shared
limits, the one-second gate and RFC 9112 §§9.3.2 and 9.6 behavior.
No scheduling or HTTP changes on the client.

Check timer counts on controlled empty turns and force a publication
in each gap of the sleep protocol. Keep any new misses in both
admission orders. Earlier sleep can cost additional wake writes on
busy connections. This experiment cannot rank throughput.
