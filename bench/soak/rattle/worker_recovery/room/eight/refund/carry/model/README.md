# When is cleanup owed?

[Carry.tla](Carry.tla) models two workers sharing three credit units.
Each holds at most one grant of one or two units. A full body requires
two. A tiny chunked body can take the same two units. Intervals begin
with the first positive grant and end on restoring all credit, even
when the budget was never exhausted.

In the [experimental adapter](../carry.patch), `Reservation::take_body`
subtracts twice the charge if it fits. `Refund` models the successful
atomic update in `Reservation::drop`. The low bit remembers earlier
full refunds in the interval. Restoring capacity clears it. The winner
keeps the decision locally and calls `release_kept()` in a later
`Finish`. Another worker may reserve credit in between.

The independent specification uses outstanding charges and decoded
body classes. `history` records a full refund since the last restoration.
`owed` names workers that must still call cleanup. TLC checks the packed
balance and bit, one refund per grant and exactly one call by each
selected worker. Tiny-only intervals select nobody.

With the pinned jar in `TLC_JAR`, run from the root.

```sh
python -B -m bench.soak.rattle.worker_recovery.room.eight.refund.carry.model.check
```

TLC explored 44 distinct states for the packed policy. The
[runner](check.py) also requires five counterexamples.

* Looking only at the final body misses an earlier full refund.
* Testing the charge alone selects a tiny body.
* Loading the balance separately can miss restoration after a new grant.
* Even a correctly selected call can start with new credit in use.
* Overlapping grants can keep the bit set forever. Both workers keep
  returning credit, but the balance never reaches capacity.

Assume no overflow, one modification order, no side effects during
retries and weak fairness of each worker's refund and finish steps.
Zero charges and refusals leave the balance unchanged. The model omits
wire timing, retry costs and allocator effects. [Lean](../Carry.lean)
covers the arithmetic separately.
