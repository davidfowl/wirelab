# Which failure should the producer report?

[#162](https://github.com/davidfowl/http11/issues/162) concerns the [first-cause counters](../../../src/csharp/Http11/README.md) in [#10](https://github.com/davidfowl/http11/issues/10). It is a local application contract. RFC 9112 §§7.1 and 8 describe chunk completion and incomplete responses. They do not prescribe operational metrics.

## Follow a single exchange

1. Queue two GETs on a deterministic connection. The handler starts a streaming response. The transport accepts the head, then holds the generated chunk `3\r\nabc\r\n`.
2. Have the producer return normally without awaiting its pending write. [ProduceAsync](../../../src/csharp/HttpResponseBody.cs) closes the writer under its lock and creates a completion source because a write is still busy.
3. Fail the held transport. Both the original and corrected servers wait for the write to end before returning its pooled buffer. The [test](../../library/csharp/MetricsChecks.cs) checks the chunk is intact immediately before the transport ends. It requires exactly two transport calls, one handler, no successor dispatch and exactly one outcome.

At 6cb6bce the drain could set `broken`, turning the abandoned operation into a transport exception at the end of ProduceAsync. A later stop or deadline could likewise determine the reported outcome. The fix uses the existing `pending` marker after the join. It raises the existing application failure on this normal exit. An earlier exception propagates through cleanup and bypasses that check. This also selects the existing listener handling for committed producer failures. The writer still waits for a transport that ignores cancellation.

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

At 1d407a8 reviewer `replay151` reproduced the first nine schedules and both controls in a separate checkout. Then the reviewer made the producer throw OperationCanceledException or return a cancelled ValueTask while its write remained pending. Both bypassed the normal exit. The subsequent host stop or timeout could still take precedence. The updated code records application failure when the cancellation has a different token and the response token is still live. It rethrows the original exception, preserving cancellation for a borrowed stream. A server cancellation already requested at the check still follows the server path. Duplex input retains its existing cleanup policy.

## What connects the checks to the implementation?

[The inspector](il.py) reads the Release state machine, checks the receiver and locals, resolves field and constructor metadata, and extracts the 94-byte normal exit. [Lean](FirstCause.lean) checks the recognized code against the decision over all four Boolean inputs. The inspector rejects `failed` in place of `pending`. Lean rejects the inverted branch. Adding the exception filter moved the remaining-length locals to slots 13 and 14. The checker verifies their types. This proof assumes correct field values after the join and the reviewed instruction interpretation. It does not prove the CLR, lock, join, exceptional exits or counter increment.

[The model](Outcome.tla) considers one committed exchange, one pending write and one transport failure, host stop or timeout. It assumes weak fairness of the worker and transport and eventual termination of the write. An independent variable records which event came first. TLC explores 35 distinct states for the current rule. With the first-cause invariant removed, the previous rule also passes the count, lease and progress checks. Restoring it exposes the late overwrite and two reversed priorities. Skipping the join violates the lease invariant. The model covers the pending-write decision and preceding external failures. Producer self-cancellation is covered by the executable tests.

## Reproduce

Use SDK 11.0.101 and runtime 11.0.1. Run from the repository root. The narrow comparison uses a scripted stream. The general metrics suite also opens ephemeral TCP sockets.

```sh
source env.sh
python -m tests.server.abandoned_write.run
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
