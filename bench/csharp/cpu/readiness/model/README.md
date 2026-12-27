# Can a ready socket get a worker?

[Slots.tla](Slots.tla) starts two handlers on two pool workers. Once
both handlers have parked, an independent probe has socket data pending.
`Read` represents executing its read continuation on one free pool worker.
A synchronous wait occupies that worker, an asynchronous wait returns
it, and offloading moves the wait to one of two dedicated threads.

## Replay

Run from this folder with Java and the TLC jar. [check.sh](check.sh)
keeps generated files in a temporary folder and checks the stalled state.

```sh
bash check.sh /path/to/tla2tools.jar
```

TLC 2.19 (5a47802) with one model-checking worker produced these results.

| External release | Wait | Distinct states | Outcome |
|---|---|---:|---|
| Disabled | Async or dedicated | 12 | Probe eventually read while both waits remain active |
| Disabled | Synchronous on pool | 5 | Expected deadlock at trace state 4 |
| Enabled | All three modes | 40 | Probe eventually read and both handlers finish |

**Witnesses.** In each mode, park handler 1, park handler 2, then mark
the probe ready. Async and dedicated modes allow Read immediately.
Synchronous mode leaves both workers blocked with data pending. An
independent controller can release them without a pool worker. One
recovery trace continues with Release → Finish(1) → Read → Finish(2).
When enabled, Release can race the read. Only the first check
establishes progress with release withheld.

**Limits.** Weak fairness of Work excludes endless stuttering while a
step is available. Each step advances this finite workload. The model
assumes handoffs succeed, no competing tasks and no new arrivals.
It neither models default .NET worker injection nor predicts scheduler
delays. A fixed pool with no spare worker is a controlled case. Socket
readiness does not by itself establish when a compiled callback runs.
