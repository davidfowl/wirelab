# Can an upload disappear during a handoff?

[Issue #339](https://github.com/davidfowl/wirelab/issues/339) asks when the
shutdown monitor may stop waiting. After 100 Continue and the bytes `ab`,
one buffered upload is waiting in a seat. The next byte `c` wakes a worker
but leaves it one byte short. It must park again to receive `d`.

[Transfer.tla](Transfer.tla) checks that a decision to drain requires both
reads to have completed. Each arrow is a separate step. A monitor can
run between any two steps.

```text
seat → taken → slot → returning → seat → taken → slot → retired → gone
                    c                                 d
open = 1 until the last arrow, then 0
```

In [the original monitor](https://github.com/davidfowl/wirelab/blob/da78d377/src/rattle/src/shutdown.rs#L311-L331),
the seat and worker observations happen under different locks. Even a
single snapshot of both tables would miss the moving connection.

| Guard | Counterexample during grace |
|---|---|
| Original, separate observations | Sample an empty room while a worker owns the upload. Read `c`, clear the slot and park again. The monitor sees an empty slot while the seat is occupied. |
| Single snapshot, taking | [Take the seat](../../../../../src/rattle/src/room.rs) before the worker publishes the slot. Both tables are empty. |
| Single snapshot, returning | Read `c` and clear the slot before returning the upload to its seat. Both tables are empty. |

The revised decision checks the open count under the shutdown lock along
with the slots. The connection keeps its place across both moves.
[The worker](../../../../../src/rattle/src/shutdown.rs) retires its slot
before the room releases that place. The model assumes the count stays
charged until release and the monitor reads its current value. It does
not derive those facts from the compiled code.

## Replay

From the repository root with the pinned TLC jar available, run
`python -B -m tests.server.shutdown.quiet.transfer.model`. Set `TLC_JAR`
if the jar is outside the sibling `scratch` directory.

TLC explored 36 distinct states with the count guard and checked
`Drained` and `Prompt`. Both table guards failed `Drained`. Separate
checks require all three counterexamples above so the shortest failure
cannot hide a second one.

The bound is one connection, one worker, two reads, one return to the
room and closed admission. Successful final delivery and retirement share
a step. Grace stays live. No fairness is required of the client or worker.
Weak fairness of monitor steps gives only conditional progress. Once the
connection is gone, the monitor eventually reports drain. The model
abstracts wakeups and time. It cannot establish deadline enforcement,
cancellation, exact reply bytes, scheduler progress or native execution.
[The keeper model](../README.md#what-the-model-adds) checks wakeups separately.
