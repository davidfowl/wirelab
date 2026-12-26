# Can one worker leave two reservations outstanding?

[Parked.tla](Parked.tla) checks the [one-worker schedule](../capture.py)
with both completion orders. The driver admits fixed first. TLC allows
either admission order. The fixed request costs 65,536 bytes and the
chunked request costs 4,194,304 even though it delivers 98,304. Together
they exhaust 4,259,840 bytes.

* `Take` models [Reservation::take](../../../../../../../../../src/rattle/src/lib.rs#L829-L850)
  before the single 100 Continue (RFC 9110 §10.1.1).
* `Park` combines saving the upload with `Reservation::keep`. In
  [room.rs](../../../../../../../../../src/rattle/src/room.rs), `Record::join`
  moves the upload into the guest and `Guest::slot` moves it back.
  After both park, `Probe` requires 503 for a one-byte Expect request.
* `Resume` reconstructs the reservation on the held path without a
  second subtraction or Continue. Allow one additional park per body.
  `Finish` includes output and the refund in `Drop`. A same-socket
  successor observes that refund. Other socket reads can race it.

With the pinned jar in `TLC_JAR`, run from the root.

```sh
python -B -m bench.soak.rattle.worker_recovery.room.eight.refund.parked.model.check
```

TLC visited 27 distinct states per completion order. Credit balanced at
every step and each body got one grant and refund. The [runner](check.py)
requires five failures. Refunding on park lets the extra request through.
Taking credit again refuses an admitted body. Repeating Continue fails
the grant count. Missing or duplicating a final refund breaks the balance.

Assume unchanged charges on reparse, one counter, no unrelated updates,
enough connection slots and successful I/O. With finite visits, eventual
tails and weak fairness of the next step, both exchanges finish. The
model omits scheduling delay, cancellation, parsing and allocator effects.
