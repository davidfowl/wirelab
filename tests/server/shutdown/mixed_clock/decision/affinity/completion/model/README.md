# Can disposal precede write completion?

Yes, when cancellation ends the producer wait. Here disposal means
the final call by the producer. On the successful 16 MiB path the
[earlier reset](../../../../../../../../src/csharp/ResponseBuffer.cs#L114-L126)
already clears and returns the rented array. This model's Dispose
step covers the producer's later cleanup of that empty buffer.
Publication of the public task can come later still.

[Completion.tla](Completion.tla) follows one successful fixed write
after the final [deadline check](../../../../../../../../src/csharp/HttpResponseBody.cs#L48-L54).
[SendAsync](../../../../../../../../src/csharp/HttpResponseBody.cs#L170-L206)
resets the buffer, takes the lock, clears `busy`, signals any waiter
and unlocks. Only then can the task from
[`WriteAsync(...).AsTask()`](../../../../../../../../tests/library/csharp/ShutdownProbe.cs#L136-L149)
complete. The producer normally awaits the [report](../../../../../../../../tests/library/csharp/ShutdownProbe.cs#L67-L77).

If cancellation ends [the wait](../../../../../../../../src/csharp/HttpResponseBody.cs#L219-L230),
[cleanup](../../../../../../../../src/csharp/HttpResponseBody.cs#L252-L283)
checks `busy` under the same lock. A registered waiter can resume on
another thread after the signal without taking the lock again. Thus
the [probe](../Completion.cs) can observe disposal before `Outside`.
The status sample in `Disposing` precedes the call to `buffer.Dispose`.
Publication can occur between them.

## Replay

From the root with the pinned TLC jar, run

```sh
source env.sh
python -B -m tests.server.shutdown.mixed_clock.decision.affinity.completion.model.check
```

TLC visited 45 distinct states. Skipping the drain permits disposal
before `busy` clears and fails the lease check. With the drain intact,
the [runner](check.py) requires three complete traces where the cancelled
waiter disposes between consecutive events.

| Disposal window | Public task |
| --- | --- |
| Signal to unlock | Pending |
| Unlock to publication | Pending |
| Publication to report | Complete |

The [existing controls](../../../capture.py) delay reset after success
(`commit`), publication after unlock (`lease`) or the line after task
completion (`report`). This model isolates the writer and one producer
wait. It permits cancellation after the successful check and before
the report. It assumes no further write, duplex upload or cleanup
failure. Weak fairness excludes permanent stuttering during finite
steps. The model establishes possible orders, with no scheduler timing,
EOF ordering or diagnosis of [#235](https://github.com/davidfowl/wirelab/issues/235).
