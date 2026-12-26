# Which failure should the producer report?

[#162](https://github.com/davidfowl/wirelab/issues/162) concerns the [first-cause counters](../../../src/csharp/Http11/README.md) in [#10](https://github.com/davidfowl/wirelab/issues/10). It is a local application contract. RFC 9112 §§7.1 and 8 describe chunk completion and incomplete responses. They do not prescribe operational metrics.

## Follow a single exchange

1. Queue two GETs on a deterministic connection. The handler starts a streaming response. The transport accepts the head, then holds the generated chunk `3\r\nabc\r\n`.
2. Have the producer return normally without awaiting its pending write. [ProduceAsync](../../../src/csharp/HttpResponseBody.cs) closes the writer under its lock and creates a completion source because a write is still busy.
3. Fail the held transport. Both the original and corrected servers wait for the write to end before returning its pooled buffer. The [test](../../library/csharp/MetricsChecks.cs) checks the chunk is intact immediately before the transport ends. It requires exactly two transport calls, one handler, no successor dispatch and exactly one outcome.

At 5afc2ef the drain could set `broken`, turning the abandoned operation into a transport exception at the end of ProduceAsync. A later stop or deadline could likewise determine the reported outcome. The fix uses the existing `pending` marker after the join. It raises the existing application failure on this normal exit. An earlier exception propagates through cleanup and bypasses that check. This also selects the existing listener handling for committed producer failures. The writer still waits for a transport that ignores cancellation.

## Challenge the rule

The thirteen cases use virtual time and an explicit release. A timer fires at 150 ms in the deadline cases. No sleep decides the order. Each row below expects exactly one count. The first three cases isolate normal return. The last two rows each cover two forms of producer cancellation.

| Order | Expected result | Original result |
|---|---|---|
| Producer returns, then transport fails | ApplicationFailed | TransportFailed |
| Producer returns, then write deadline expires | ApplicationFailed | ResponseTimeout |
| Producer returns, then host cancels | ApplicationFailed | Cancelled |
| Producer awaits failing write | TransportFailed | TransportFailed |
| Producer awaits write through deadline | ResponseTimeout | ResponseTimeout |
| Producer awaits write through host stop | Cancelled | Cancelled |
| Deadline fires before producer returns | ResponseTimeout | ResponseTimeout |
| Host cancels before producer returns | Cancelled | Cancelled |
| Producer awaits and catches transport failure | TransportFailed | TransportFailed |
| Producer cancels itself, then write deadline expires | ApplicationFailed | ResponseTimeout |
| Producer cancels itself, then host cancels | ApplicationFailed | Cancelled |

[The runner](run.py) builds disposable copies. Removing the pending check restores the three original mistakes. Replacing it with a check for any failed writer misclassifies the caught transport failure. Removing the independent producer cancellation check breaks all four self-cancellation schedules. The distinction is whether an operation was outstanding when the server retired the writer. The tests cannot detect a discarded operation that already finished before retirement.

## What did the independent review find?

At 4699472 reviewer `replay151` reproduced the first nine schedules and both controls in a separate checkout. Then the reviewer made the producer throw OperationCanceledException or return a cancelled ValueTask while its write remained pending. Both bypassed the normal exit. The subsequent host stop or timeout could still take precedence. At 278b897 the updated code recorded application failure when the cancellation has a different token and the response token is still live. It rethrows the original exception, preserving cancellation for a borrowed stream. A server cancellation already requested at the check still follows the server path. Duplex input retains its existing cleanup policy.

Reviewer `replay151` confirmed all 52 metrics cases and the three altered builds at 278b897. That revision could count a finished exchange **before** its write ended. The final version saves the decision and counts only after disposal. Every held-write check now reads every counter before releasing the transport. A fourth altered build restores early publication and fails all four producer cancellation schedules.

## Check a real socket

[The TCP probe](tcp/Program.cs) sends two requests to an ephemeral listener and withholds reads until the one-second response deadline cancels a pending 16 MiB write. It checks the committed head, a nonempty strict prefix containing only the expected byte, EOF, one handler invocation, one outcome and a drained stop. A write completing without blocking makes the run inconclusive and fails the check. The observed prefix size is platform dependent. Normal abandonment and both producer cancellations report application failure. Awaiting the write reports timeout. The listener still decides teardown independently from the counter after a rethrown cancellation. Observed EOF here does not guarantee a graceful close with additional unread input.

## What connects the checks to the implementation?

[The inspector](il.py) reads the Release `ProduceAsync` body, checks the receiver and locals, resolves field and constructor metadata, and extracts the 93-byte normal exit. [Lean](FirstCause.lean) checks the recognized code against the decision over all four Boolean inputs. The inspector rejects `failed` in place of `pending`. Lean rejects the inverted branch. Adding the exception filter moved the remaining-length locals to slots 13 and 14. The checker verifies their types. This proof assumes correct field values after the join and the reviewed instruction interpretation. It does not prove the CLR, lock, join, exceptional exits or counter increment.

[The model](Outcome.tla) considers one committed exchange, one pending write and one transport failure, host stop or timeout. It assumes weak fairness of the worker and transport and eventual termination of the write. An independent variable records which event came first. TLC explores 44 distinct states for the current rule. With the first-cause invariant removed, the previous rule also passes the count, lease and progress checks. Restoring it exposes the late overwrite and two reversed priorities. Skipping the join violates the lease invariant. The trace `CancelSelf → Fail(abort) → FinishIO → Join → Dispose` maps to the host-stop cases in the last table row. Deferring the decision to cleanup breaks first cause. Publishing immediately in CancelSelf breaks the count invariant. The model treats retirement and observation as atomic and does not model timer delivery or the socket close.

## Reproduce

Use SDK 11.0.101 and runtime 11.0.1. Run from the repository root. The narrow comparison uses a scripted stream. The general metrics suite also opens ephemeral TCP sockets.

```sh
source env.sh
python -m tests.server.abandoned_write.run
dotnet run -c Release --project tests/server/abandoned_write/tcp
python -m tests.server.abandoned_write.model
dotnet build verification/inspect -c Release
dotnet build tests/library/csharp -c Release
python -m tests.server.abandoned_write.il
checks=tests/library/csharp/bin/Release/net11.0/Checks.dll
dotnet "$checks" metrics
dotnet "$checks" async-response
dotnet "$checks" producer-close
dotnet "$checks" write-lifetime
python conformance/suite.py conformance/project.json --servers-only ".NET 11"
```

## Integration limits

On f1ab2dd, reviewer `review139` and the integration run each reproduced
52 metrics schedules, four TCP cases, the IL and Lean checks, and all six
TLC counterexamples. The thirteen scripted schedules found 3, 1, 4 and 4
disagreements in the previous, widened, deferred and early variants.

Two further observations were unchanged from 959a7f9. Throwing cancellation
with the **live response token** before a later stop still counted as
Cancelled. [#168](https://github.com/davidfowl/wirelab/issues/168) tracks
that ambiguity. The clock check itself can throw with the same token before
the timer runs. Also, catching a transport exception and then throwing an
independent cancellation counted as ApplicationFailed. The normal-exit proof
does not decide either exceptional path.

## What if the exception carries the live server token?

[#168](https://github.com/davidfowl/wirelab/issues/168) covers one
non-duplex producer after the head has been committed. The token can
still be live when the clock reaches the deadline. In that case
[ResponseDeadline.Check](../../../src/csharp/HttpResponseBody.cs) throws
with that token before the timer callback runs. A producer can also throw
with exactly that token while time remains.

[The schedules](../../library/csharp/MetricsChecks.cs) hold the second
write and suppress timer delivery. The producer throws one TimeSpan tick
before, exactly at or one tick after 150 ms. At and after the deadline we
also return normally so the server's own clock check throws. For each
schedule a host stop or a timer follows while the buffer is still leased.
The borrowed caller must see cancellation with the original token. For
explicit throws the exception object must also be the original. All
counters stay zero until the write finishes. The first two requests are
already queued but only the first handler runs.

| Matching token at the sample | Later stop at 7801a1e | Later timer at 7801a1e | Either signal after the fix |
|---|---|---|---|
| 1,499,999 ticks | Cancelled | ResponseTimeout | ApplicationFailed |
| 1,500,000 or 1,500,001 ticks | Cancelled | ResponseTimeout | ResponseTimeout |

The server checks token state in the exception filter and samples elapsed
time in the catch block before awaiting cleanup. These are separate reads.
The rule uses the sampled time, which can differ from the instant the
producer threw. An already signalled server token or duplex input bypasses
the filter. A cancellation from a different token retains the application
classification when the server token is live.

```sh
source env.sh
dotnet build tests/library/csharp -c Release
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll metrics
python -m tests.server.abandoned_write.token_control
python -m tests.server.abandoned_write.token_model
```

The [control](token_control.py) needs Git history through 7801a1e. It
samples the manual clock while time is frozen, then reads the single
published counter. Reviewer `blood` reproduced the original ten schedules at 3431643.
Ignoring token identity still passed all 62 metrics schedules. Six more
schedules now throw with a different cancelled token. Four catch that
change. At the same three offsets the distinct token must preserve the
application outcome and the original exception.

Across sixteen cases the previous build missed six, a strict greater-than
comparison missed four, relying on token identity missed two, and relying
on the clock missed four. [Lean](Token.lean) checks all eighty observations, including the
disagreements, and proves the sampled decision survives finite sequences
of stop, timer and cleanup events. The existing IL proof covers the normal
exit only. The exceptional path is connected by executing these builds.

[TLC](Token.tla) combines the filter and clock sample into one observation.
It explores two token identities, three elapsed values, one pending write
and optional later signals. The current model reached 102 distinct states.
Counting alone also passed on the old rule. Under weak fairness of cleanup
and write completion, publication follows disposal. This does not prove
timer delivery, CLR behavior or termination of an uncooperative write.
