# What has finished when sampling crosses the stop limit?

[Observer.tla](Observer.tla) checks one mixed expiry. The original
[deadline callback](../../../../../../../capture.py) invokes
[Decision.Sample](../../../../../../../Decision.cs) synchronously.
Assume the paused connection registered first on the same token and
remains registered. The later diagnostic registration runs first in
reverse registration order. Both samples finish before
[Paused.Forward](../../Paused.cs) enters. The [joined build](../capture.py)
retains the callback timestamp and runs the samples after the host
joins the listener and reports, before the dumps.

Run from the root with the pinned jar in `TLC_JAR`.

```sh
python -B -m tests.server.shutdown.mixed_clock.decision.affinity.completion.runtime.stop.exit.observer.model.check
```

TLC explored 959 distinct states per placement. The [checker](check.py)
requires a completed trace in each where writers 2 and 3 have reported
by the 2,000 ms cut and writer 2's sample spans it.

| Placement | At the cut |
| --- | --- |
| Inline | Writer 1 has yet to enter its forwarding callback. |
| Joined | The listener and all three reports have joined. |

Neither has begun writer 3's sample or printed stop. Skipping the
report join permits a false joined marker. Making the writer 2 commit
wait for `Decision.Sampled` deadlocks the joined model. The driver
excludes such holds.

As in [PausedExit](../../model/), cancellation return can race transport
exit and writer 1's report can race slot release. Events occur once.
Assume weak fairness of the combined step, finite operations, successful
control I/O and no independent cancellation of writer 1. The cut checks
ordering only. [Lean](../Observer.lean) partitions measured intervals.
The model neither predicts costs nor reconstructs earlier task statuses.
