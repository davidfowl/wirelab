# What survives the next visit?

[Window.tla](Window.tla) compares the two resize placements on the
same read outcomes. Model one admitted body, two workers and at most
two visits. The [reservation](../../model/) stays held throughout.
The [soak adapter](../../../../../../../../../../src/rattle/checks/soak.rs)
checksums decoded bytes at `/sum`. Both test bodies (65,536 fixed and
98,304 chunked) have room for this prefix in one content segment.

Start with 8,192 bytes and that many slots. In
[Cursor::collect_into](../../../../../../../../../../src/rattle/src/request_body.rs)
the next window after an 8,192-byte read is 16,384. The ordinary code
resizes before `source.direct`. The [candidate](../defer.patch) resizes
inside the callback. Both truncate to the old length plus bytes received.

* [Intake::input](../../../../../../../../../../src/rattle/src/room.rs)
  can park without calling read. Only the eager path asks for 24,576
  slots on that first skipped step.
* With patience left and another worker free, a read can return
  WouldBlock before the deadline. Both paths requested space even
  though neither collected a byte.
* Each successful read here takes 8,192 bytes. Stop the prefix after
  two successful reads or a second park.

[Session code](../../../../../../../../../../src/rattle/src/lib.rs)
uses `keep_upload` on parting. `Record::join` and `Guest::slot`
transfer the vector. The next visit starts with the saved length
and capacity, a fresh 8,192-byte window and zero initial patience.
[Visit logs](../visits.patch) can check the transfer but cannot tell
which callbacks ran inside a visit.

With the pinned jar in `TLC_JAR`, run from the root.

```sh
python -B -m bench.soak.rattle.worker_recovery.room.eight.refund.parked.window.model.check
```

TLC explored 33 distinct states. The [runner](check.py) requires the
eager skip, deferred timeout and change of worker as counterexamples.
Sharing the vector between workers or shrinking its capacity on transfer
also fails. As in [Lean](../Window.lean), capacities are minimum required
slots assuming successful growth and no shrink on truncate. Weak fairness
only guarantees completion of this finite prefix. No allocator size,
RSS recovery, deadline or real scheduler behavior follows.
