# Can one queued client displace two owners?

[Seat.tla](Seat.tla) starts full, after the first positive scan. One
returning worker has passed its initial fullness check. The watcher
can retire one different, eligible idle connection. Both can see the
same queued client. Count the worker's commitment to announce close
and the watcher's retirement, even before another socket is accepted.

* In [the disposable build](build.py), `hand_over` samples departures,
  checks fullness again, probes the queue and checks for another
  request. `Claim` combines the locked `allow_claim`, successful CAS and
  move publication. Only one worker competes.
* `make_room` samples the move stamp and takes the generation with
  `longest`. After the outer checks, `Retire` tests fullness, generation,
  move stamp and live claim again under the table lock before `give_up`.
* Each `vacate` increments departures before `leave_place` decrements
  occupancy. These form one table operation. `Release` models the
  worker's later departure. `Refill` consumes the waiter and restores
  fullness without rolling back the generation.

[Lean](Seat.lean) proves that, without overflow, the final worker
predicate holds exactly when full with no intervening vacancy. The
CLI evaluates the helper on observed generation, current generation
and full bit. The examples below give 0, 0 and 1 on separate lines.
The witness uses the same predicate as the Blood helper. It does not
prove the compiled code or recover generations from timing samples.

```sh
source env.sh
lean -DwarningAsError=true --run bench/blood/return_seat/Seat.lean 7,8,1 7,7,0 7,7,1
# Set TLC_JAR to the pinned tla2tools.jar
python -B -m bench.blood.return_seat.model
```

TLC checked 68 distinct candidate states. The [runner](model.py)
requires both successful orders, including refusal of a stale claim
after refill. The original checks allow two commitments. Removing
the final watcher guard also permits both after a worker wins.
Ignoring the worker's generation comparison lets a refill hide
a vacancy. Omitting the second fullness check lets the worker sample
the **new** generation while vacant, see the waiter, then commit after
refill with matching generations.

In the nine-seat case, `Confirm` sees demand before the worker claims.
`Expire` lets the claim cross the [100 ms boundary](../../../src/blood/idle.blood)
after publication but before the locked decision. The worker still
holds its seat. Expiry leaves its move stamp intact. The runner
requires a veto while still full with an unchanged generation and
an expired claim. Ignoring just the changed stamp allows both closes.
The diagnostic pauses model this order. Watcher resumption precedes
the locked check and the release marker follows the occupancy change,
so those two markers alone cannot identify which guard vetoed.

This is a safety check. Assume quiet sockets at the final reads, a
stable waiter until accept, distinct move stamps and successful refill
when performed. The model groups outer checks and treats refill as one
step. It abstracts the expiry boundary as an event and excludes expiry
before the outer checks, when a slow sender can lose priority. It
omits more arrivals, additional workers or retirements, errors and
shutdown. No fairness assumptions or claims about response delivery,
scheduling or deadlines.
