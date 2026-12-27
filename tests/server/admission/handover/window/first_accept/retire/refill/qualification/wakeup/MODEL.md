# What does a listener event authorize?

[Wake.tla](Wake.tla) checks the [disposable watcher](build.py) built
from the [qualification candidate](../production.py). The baseline
[Blood listener](../../../../../../../../../../src/blood/room.blood)
registers readable interest without edge triggering. In the experiment
a due scan at capacity can also register after finding an eligible
oldest peer, no live claim and an empty queue. A failed confirmation
waits the full interval before it can arm again.

Each tick is 50 ms. Start at an empty scan on tick zero. At tick one
zero to two arrivals join the queue. Model one retirement per turn.

* `Poll` obtains a listener event. `Wake` models `welcome` consuming
  the arm and making the scan due. A client can leave between those
  steps or before the scan. A vacancy, claim or protected peer can
  disqualify the turn. Stop ends the prefix.
* `Scan` rechecks the gate and demand. A fresh positive clears the arm
  and requires a second positive at least one tick later. An empty scan
  after a stale event can arm again. A missed event or failed registration
  leaves the two-tick timer in effect.
* `Refill` can take zero or one tick. Only a successful refill with
  further demand and a clear gate sets the next scan one tick after
  acceptance. Confirmation still costs another tick.

## Replay

From the root with the pinned jar in `TLC_JAR` run

```sh
source env.sh
python -B -m tests.server.admission.handover.window.first_accept.retire.refill.qualification.wakeup.model
```

TLC checked 3,966 distinct states. The [runner](model.py) rejects
immediate confirmation, trusting stale readiness, ignoring a delivered
wake, losing the fallback on registration failure, skipping the refill
gap and repeatedly polling a still-armed readable listener without
advancing the scan.

Three traces qualify the timing result. With immediate refills the
second accept can occur at tick four after a wake, or tick five via
the timer after registration fails. With two delayed refills the
second can still be pending on entry to tick seven. The model retains
that counterexample and checks no remaining demand at tick eight if
the gate stayed eligible and the watcher did not stop.

Assume prompt level delivery in the wake case, exact timer ticks and
weak fairness of the combined steps. This excludes permanent stuttering
but permits the faulty poll loop. Departures and disqualification are
one-way. The model collapses the final selection and retirement into
one step and assumes a remaining client can be accepted. It omits
unbounded spurious events, accept backoff, stop races inside a step,
worker dispatch and reply times. It cannot establish a one-second
deadline. Keep the [idle timing](../../../Delayed.tla) and
[batch departure](../../../../../watch/batch/departures/Admission.tla)
checks separately.
