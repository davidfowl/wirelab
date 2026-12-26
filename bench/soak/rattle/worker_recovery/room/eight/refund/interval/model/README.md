# Can overlapping grants postpone every call?

[Interval.tla](Interval.tla) keeps the threshold of eight and reduces
capacity to two equal charges shared by two workers. Each worker holds
at most one grant. A successful 4 MiB collection and a one-byte chunked
upload both cost one unit. Only the full body advances the count.

In the [enabled diagnostic](../interval.patch), `Grant` is the successful
checked subtraction in `Reservation::take_body`. It preserves the low
three bits of `8 * free + count`. `Refund` is the successful update in
`Reservation::drop`. It resets the count at eight or on full credit
restoration. The worker uses the old value to decide whether it owes
one `release_kept()`. It makes that `Call` later, before its next grant.

The reference uses the outstanding owners and decoded body classes
to track the expected count and which workers owe a call. TLC checks
agreement after every step, credit conservation, eventual returns and
calls, and recurring calls given recurring full refunds. Run from the
root with the pinned jar in `TLC_JAR`.

```sh
python -B -m bench.soak.rattle.worker_recovery.room.eight.refund.interval.model.check
```

The enabled policy passed in 56 distinct states. The [runner](check.py)
requires six counterexamples.

* Erasing the count on grant loses an earlier full refund.
* Counting every charge selects a tiny-only refund.
* Calling at seven passes the balance and count checks but violates ownership.
* A call can run with credit in use.
* With the [previous bit](../../carry/model/), full refunds can continue
  forever without a call when the workers keep overlapping.
* With the counter, overlapping tiny uploads alone can keep an earlier
  positive count below eight forever.

Assume a single atomic modification order, accurate body flags, no
overflow or retry side effects, and weak fairness of each worker's
refund and call. Refusals and zero charges leave the word unchanged.
[Lean](../Interval.lean) covers other charge sizes. This model gives
no wall-clock bound, allocator result or guarantee of global idleness.
