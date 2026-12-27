# When can the next held return run?

[Revisit](Revisit.tla) starts after the first protected pop with one
successor. Keep the [seat-before-drain order](../../drain_dispatch/model/)
and compare the [two marker lifetimes](../build.py). Run with pinned
TLC 2.19 from the repository root.

```sh
TLC_JAR=/path/to/tla2tools.jar python -B -m bench.blood.drain_events.model.model
```

TLC checked 3,636 distinct states. With the marker kept until cutoff,
the watch cannot grant the successor while the first worker is absent
before cutoff. It requests another look within 10 ms, clipped to the
remaining budget. Grant includes permission to pop at cutoff even
without an explicit `release_one` event.

The runner requires four counterexamples or witnesses.

* The original marker expires at 10 ms, before the 35 ms worker hold ends.
* Asking for another 10 ms unconditionally can exceed the cutoff.
* With 20 ms left at the pop, even the new rule can grant at 20 ms
  while the first worker is absent.
* With 60 ms left, the seat can be back at a 40 ms grant measured from pop.

Assume a full, running listener, no competing work, no handback, no slot
reuse and no further joins. The worker can publish at or after 35 ms
or stay absent. A visible drain lasts to cutoff. The seat and drain
reads can straddle publication. Logical milliseconds advance during
waits and earlier reports may interrupt them. Weak fairness excludes
infinite stuttering, so the watcher eventually grants. This bounds
the requested wait only. It cannot establish native scheduling time,
the exact publication instant or an HTTP deadline.
