# Which error should the caller see?

A caller sends a request. The write fails. Closing the stream also fails. Which exception reaches the caller?

In [the previous C# client](https://github.com/davidfowl/wirelab/blob/c43589e/src/csharp/ClientConnection.cs), the answer was the **close failure**. A throw from the asynchronous `finally` replaced the first exception. Even a complete 204 response could disappear this way. Counting sent bytes, callbacks and open connections missed this distinction.

## The same cleanup under five different outcomes

We used a custom duplex stream with a valid reply or an injected write failure. It could cancel the caller just before returning bytes or throw from disposal. Here is what changed in the public API.

| Experiment | Previous build | Current build |
|---|---|---|
| Write throws, close throws | Cleanup error | Original write exception |
| Complete 204 with Connection close, close throws | Cleanup error | Completed 204 |
| Cancel a pipeline write, close throws | Cleanup error | Cancellation |
| Cancel as a complete CONNECT 200 arrives | Live tunnel | Cancellation |
| Cancel as a complete Upgrade 101 arrives | Live upgraded stream | Cancellation |

For the first three cases the same connection now exposes the secondary error as [RetirementError](../src/csharp/ClientConnection.cs). The last two cases used a successful close in the original experiment. The [regression tests](../tests/library/csharp/RetirementChecks.cs) also make close fail in both cases.

A failed close leaves resource release uncertain. HTTP send permission is permanently revoked before invoking transport code. We await automatic disposal and record its exception separately. The application can log it after the operation completes. When the application explicitly disposes a live connection or transferred stream, the owner that starts disposal receives any exception directly. A subsequent call does not repeat or join an already claimed disposal.

## When does the switch take effect?

[RFC 9110 §9.3.6](https://www.rfc-editor.org/rfc/rfc9110#section-9.3.6) defines successful CONNECT. [§7.8](https://www.rfc-editor.org/rfc/rfc9110#section-7.8) defines Upgrade. Neither specifies a .NET cancellation contract. A peer can already have switched by the time the local application cancels. Returning that stream to the HTTP pool would give the next parser bytes belonging to another protocol.

```mermaid
flowchart TD
    A[Valid switching head and saved suffix] --> B{Cancellation observed?}
    B -->|Yes| C[Retire and report cancellation]
    B -->|No| D{Atomically claim busy connection}
    D -->|Disposal won| E[Report disposal and publish nothing]
    D -->|Handoff won| F[Return stream and suffix to protocol]
    C --> G[Record any automatic cleanup error separately]
```

The cancellation check and the ownership change are separate operations. TLC rejected the stronger claim that a cancelled token can never coexist with a successful handoff. It found the sequence **sample clear → cancel → claim**. The new owner must dispose a returned stream even if cancellation has since fired. The client can reject cancellation observed at the checkpoint. It cannot retract an already transferred stream.

## How do we tell whether the fix works?

| Deliberate change | What catches it | What survives |
|---|---|---|
| Leave the state busy after a successful claim | Lean rejects the compiled constants. Disposing the old HTTP client closes the transferred stream in the public test. | The switching head still parses correctly. |
| Remove the final cancellation sample | The instruction check rejects the missing guard. The controlled peer gets a successful handoff after it cancels. | The atomic ownership constants are unchanged. |
| Rethrow an automatic cleanup error | The public test loses the original error. TLC violates Primary. | The ownership proof passes. Removing Primary also lets the faulty model pass. |
| Remove the post-flush pipeline check | Inspection rejects the missing checkpoint. | The read guard still prevents transport I/O. Removing both checks makes the observer see an extra read. |

[Lean](../lean/Retirement.lean) compares an arbitrary list of terminal attempts with an independent rule. Discard transfers whose sample saw cancellation, then select the first remaining attempt. An atomic exchange for disposal and a conditional exchange for transfer must produce exactly that owner. The [.NET checker](../evidence/check-retirement.py) reads five operands from the Release assembly and checks the shape of the disposal and handoff branches. The proof assumes a busy starting state, atomic operations that return the old state, correct interpretation of instructions and faithful scheduling of attempts. It does not verify the entire state machine, runtime, parser or stream.

[TLC](../tla#retirement-and-handoff) separates cancellation, claims, completion and error reporting. The [public tests](../tests/library/csharp/RetirementChecks.cs) include an asynchronous close held pending while a successor is refused. Neither guarantees timely return if a transport never completes.

[Blood](../src/blood/connection.blood) closes its linear descriptor when a send or a pipeline ends and the connection may not be used again. It does not report an error from that close. The owner still has to call `close`, which then does nothing. Its [consuming switch](../src/blood/client_handoff.blood) preserves an I/O error if close also fails. [Rattle](../src/rattle/src/connection.rs) takes the reader out of its optional slot, then drops it on failure or transfers it on success. Drop has no error return. Blood now reports a close failure alongside a refusal as `.Refused(cleanup)`. A transport failure still takes precedence over any subsequent close error. [Compare the three outcomes](SWITCH-FAILURE.md). The compiled ownership check here covers C# only.

## Reproduce

Run from the repository root with the pinned .NET 11, Lean and TLC tools.

```sh
dotnet build verification/inspect -c Release
dotnet build tests/library/csharp -c Release
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll retirement
python evidence/check-retirement.py
python evidence/check-pipeline-write.py
python conformance/check.py --lean --tlc ../scratch/tla2tools.jar
```

The 33 local lifetime checks are separate from the portable wire counts. The mutation scripts change copies in temporary directories. [Guidance for another implementation](../conformance#check-retirement-and-cancellation).
