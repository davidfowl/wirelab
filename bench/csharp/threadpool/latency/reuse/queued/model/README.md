# Which stop can still prevent callback entry?

[Dispatch.tla](Dispatch.tla) starts with one admitted request, a buffered
body and one unit of body credit. The [queue test](../Queue.cs.in) can
hold the worker before the [dispatch check](../../../../../../../src/csharp/Server.cs#L971-L997).
The model separates three events that can each race shutdown.

1. **Worker** lets the queued request resume. It still owns the credit.
2. **Check** records the stop state visible to the linked token. Host
   abort or grace expiry skips dispatch. Graceful drain alone allows an
   admitted request to proceed.
3. **Enter** starts the callback. Cancellation between Check and Enter
   can leave the callback running with a cancelled token.

Cleanup returns the credit once after skipping dispatch or finishing the
handler. Here the handler finishes before cleanup. Deferred work that
retains the reservation is outside this model.

## Replay

From this folder with Java and the TLC jar, run

```sh
bash check.sh /path/to/tla2tools.jar
```

TLC 2.19 (5a47802), one worker, explored 30 distinct states to depth 7.
The guarded version passed the cancellation and credit invariants and
eventually finished. The script also requires these three counterexamples,
checks the failed invariant and last state, and prints each trace.

| Change | Shortest trace from the queue | What failed |
|---|---|---|
| Omit guard | Abort → Worker → Check sees abort → Enter | AtCheck |
| Release credit on dequeue | Worker returns credit while still ready | Credit |
| Require no entry after any abort, with guard enabled | Worker → Check sees open → Abort → Enter | NoLateEntry |

The last trace rejects an overly strong specification. Sampling
cancellation and entering the callback are separate operations.

**Bounds.** One host can abort directly or drain and optionally expire.
Stop transitions model visibility of cancellation, with no delivery
delay or wall clock. The [Lean model](../Decision.lean) treats admission
and body timers separately. This check assumes those other gates pass.
Weak fairness of Work assumes eventual worker release, dispatch steps
and handler completion. It establishes no time bound, thread pool
capacity, concurrent credit accounting or compiled C# behavior.
