# Can matching worker tokens identify continuation CPU?

No. [WorkerClock.tla](WorkerClock.tla) follows one successful write from
the final deadline check through the synchronous buffer reset. Each pair
below gives the thread token and cumulative CPU in abstract units.

| Schedule | Checked | Before | After |
| --- | --- | --- | --- |
| Continue inline | (1, 5) | (1, 6) | (1, 7) |
| Queue, run unrelated work, resume on the same thread | (1, 5) | (1, 6) | (1, 7) |
| Queue and resume on another thread | (1, 5) | (2, 6) | (2, 7) |

The first two rows give identical samples. In the second, another task
used the CPU between the first two reads. In the third row, subtracting
the first two clock values gives a plausible positive number even
though neither thread used CPU in that interval.

The [probe](../capture.py) samples inside `Decision.Leave` and again in
`SendAsync` after the [await](../../../../../../../../../src/csharp/HttpResponseBody.cs#L175-L189).
There is no await between the two samples around
[Reset](../../../../../../../../../src/csharp/ResponseBuffer.cs#L114-L126).
[WorkerClock](../WorkerClock.cs) must observe one token across that
synchronous call. Even then, the bracket includes sampling and any
injected delay. It cannot isolate the array clearing cost.

## Replay

```sh
source env.sh
python -B -m tests.server.shutdown.mixed_clock.decision.affinity.completion.runtime.model.check
```

TLC visited 29 distinct states. The [runner](check.py) requires all
three schedules, a trace with extra CPU inside the reset bracket and
a failure when the after sample uses the other token.

The model assumes two stable, unique thread tokens, independent exact
CPU clocks, at most one unrelated operation and one or two units of
CPU inside the bracket. Weak fairness excludes indefinite stuttering
during these finite steps. It models neither Linux accounting freshness
nor wall time, runnable wait, callback timing or the .NET scheduler.
