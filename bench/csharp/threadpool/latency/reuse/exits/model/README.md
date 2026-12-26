# Can independent GETs finish before the producer is released?

[Exits.tla](Exits.tla) starts with one response producer suspended in a
write. Success, exception and cancellation can each resume on a worker
or on the single socket loop. A guarded exit on the loop queues a pool
handoff before application code runs, including any catch or finally.
That code then waits synchronously or asynchronously for release.

Two GETs on other connections need the same loop. Once the producer
pauses, either GET can finish first. The model releases the producer
only after both finish. The [pressure harness](../../pressure/) uses
eight GETs and can release the producer through stdin after a deadline.
This model deliberately removes that escape to check progress before
recovery. Its deadlock represents a dependency cycle during the pause.
The test process can still recover.

## Reproduce

Run from this folder with Java and the TLC jar. The script creates the
configurations in a temporary directory, prints the traces and checks
both expected successes and both expected deadlocks.

```sh
bash check.sh /path/to/tla2tools.jar
```

TLC 2.19 (5a47802) with one worker and Java 21 gave these results.

| Guard | Exits explored | Result |
|---|---|---|
| Every exit | All three | Both GETs finish and release follows, 37 distinct states |
| Success only | Success | Same progress, 13 distinct states |
| Success only | Exception | Deadlock at state 3 |
| Success only | Cancellation | Deadlock at state 3 |

Both controls start suspended. The write exits on the loop, then the
producer waits synchronously on it. Neither GET can run and release
depends on both. The script checks the outcome, site, wait and pending
GETs in the trace. An asynchronous wait frees the loop. A synchronous
wait on a worker leaves the loop available.

## Assumptions

- Weak fairness of `Next` rules out indefinite stuttering while a step
  can change state. Every such step advances a phase or removes one GET.
  There are no retries or new arrivals. A suspended write eventually
  exits, and a queued handoff eventually runs on a pool worker.
- The guard identifies the loop correctly. There is spare worker capacity
  even with one worker blocked. Each enabled GET abstracts all remaining
  work into one step. No other application wait or scheduler intervenes.
- This is a bounded scheduling check. It gives no time bound and does
  not establish actual thread placement, exception propagation or runtime
  fairness in the compiled server.
