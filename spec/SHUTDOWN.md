# Who can still run when the listener stops?

A client sends two requests in one write. The server begins streaming the first response. An operator asks the server to stop. The client sees the last chunk, then EOF. Did the second handler run?

**Both answers fit those bytes.** In a [temporary C# build](../evidence/check-shutdown.py) we removed two checks. The second handler ran once. Its write failed on a canceled connection, so the peer saw exactly the same response as before. An application could already have updated a record.

```mermaid
sequenceDiagram
    participant C as Client
    participant S as HTTP server
    participant A as Application
    C->>S: GET /stream and GET /next
    S->>A: Dispatch /stream
    S-->>C: 200 and first chunk
    Note over S: Stop admission and start one grace period
    A-->>S: Finish the current response
    S-->>C: Last data chunk, zero chunk and FIN
    Note over S,A: Count /next calls independently of socket output
```

## Where the RFC ends

[RFC 9112 §9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2) orders pipelined responses. [Section 9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) requires closure after sending a close option and prohibits processing subsequent requests on that connection. [Sections 7.1 and 8](https://www.rfc-editor.org/rfc/rfc9112#section-8) distinguish complete chunked output from a truncated message. A process shutdown signal, request admission point and grace duration are host choices.

We serialize exchanges on a connection. A request crosses the shutdown gate after validation of its whole head and before reserving bytes or sending 100 Continue. An admitted request can still fail the resource check or its ordinary phase deadline. The host starts **one** grace period for all connections. No arrival, progress event or phase transition restarts it.

| At the gate | During grace | At expiry |
|---|---|---|
| Listening, idle, partial head | Close the listener and retire waiting slots. | No handler may start for these requests. |
| Sent 100 Continue | Accept the promised body and permit its handler. | Cancel an incomplete read. |
| Handler awaiting a result | Allow completion. Include `Connection: close` when selecting the final head during drain. | Cancel the wait. |
| Committed response | Preserve the existing framing and allow writes to finish. | Cancel pending output. Never add a success marker after a failed write. |
| Buffered successor | Leave it unprocessed even when a complete request is in memory. | Zero dispatches. |

The [C# listener](../src/csharp/Server.cs) registers cancellation while reading each head. It removes the callback before the final admission check. A concurrent stop either wins that check or permits the current exchange to finish. The session loop checks again before reading a successor. [Serialization](../src/csharp/Application.cs) samples the stop flag before preparing a new final head. A stop racing after that sample can leave the original head on the wire. The client must handle closure even without an explicit close field.

The public result describes **connection slots**. A normal drain can include an ordinary request error. A timeout requests cancellation and waits for slots to exit. A synchronous callback can prevent exit. A handler ignoring cancellation can continue application work after its connection closes. A closed socket cannot undo side effects. The shorter [TCP teardown budget](TEARDOWN.md) runs after FIN and also observes the shared deadline.

## Three different checks

| Check | What would falsify it? |
|---|---|
| [Lean](../lean/Shutdown.lean) | Over any finite post-stop history, an exchange remains live exactly when it started live, has no retirement and elapsed time is less than the original grace. A step that grants a new ID or renews time violates the adapter laws. |
| [TLA+](../tla/Shutdown.tla) | One active exchange, one idle slot, one queued successor, two ticks and a new generation. Weak fairness applies to work as a whole. TLC visits 45 states and checks progress and deadlock. Late dispatch, a fabricated terminator, immediate abort, renewed grace, early restart and missing close each fail a separate property. Remove `NoSuccessor` and the late dispatch passes in 45 states. |
| [Loopback](../conformance/shutdown.py) | Three occupied slots, including idle and partial heads. Release or expire each of four active phases. Check response boundaries, the application counter, a refused new connection and same-process restart on the same address. In the blocked write case the fixture checks a real asynchronous write is pending across stop. |

The [Lean sample](../conformance/ShutdownAdapter.lean) uses an absolute clock, fresh exchange IDs and an admitted set. Neither its step laws nor the model's atomic actions have been proved against the implementation. The model omits phase failures and abstracts cancellation as immediate at expiry. The eight schedules cover the public .NET listener. Blood and native Rattle still need lifecycle APIs and equivalent evidence. A restart on the same binary leaves rollout, rollback and external resource ownership open.

## Does the existing Continue proof still hold?

We reran [the compiled admission check](../lean/CallerIL.lean) after changing the lifetime of a request. A second compiler-generated entry into the region before the 100 write broke the previous proof. [The investigation](../docs/JOURNAL.md#117--a-cleanup-block-changed-the-compiled-proof) explains how changing the scope of reservation cleanup restored it. This check covers the transfer-coding decision on the path to Continue. The independent question of whether the exchange crossed the shutdown gate remains open at the compiled level.

## Reproduce

```sh
source env.sh
dotnet build tests/library/csharp -c Release
python conformance/shutdown.py -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll --shutdown
python evidence/check-shutdown.py
python conformance/check.py --shutdown-adapter conformance/ShutdownAdapter.lean --tlc ../scratch/tla2tools.jar
```

The implementation control requires the pipelined successor to arrive in the same read. A missing witness fails the experiment. A compiler failure, unrelated error or extra response also fails it. To bring another server, implement the [portable control protocol](../conformance#graceful-shutdown-adapter) and count handler invocations before doing any application work.
