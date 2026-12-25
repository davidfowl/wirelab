# Can a cancelled upload still deliver the last bytes?

A C# handler reads `a` from a three-byte upload. It asks for the rest into a buffer containing `???`. The connection is cancelled. What can the handler see?

| When cancellation becomes visible | Buffer | Read result | Fixed body complete | Reply or next handler |
|---|---|---|---|---|
| Before the read or while the refill is pending | `???` | Cancellation | No | Neither |
| When the destination supplies its span, after authorization | `bc?` | 2 | Yes | Neither |
| After the read, before the handler returns | `bc?` | 2 | Yes | Neither |
| Live through both requests | `bc?` | 2 | Yes | 200 followed by 204 |

**Read permission and permission to send a reply are separate decisions.** All three cancelled cases look identical on the wire. A handler that needs to commit side effects must decide how to handle cancellation. Neither a successful read nor an attempted reply guarantees the client received anything.

## Where is the decision?

[The reader](../src/csharp/Server.cs) checks cancellation and elapsed time after the decoded bytes become available. The [local policy](TEARDOWN.md#what-if-a-cancelled-read-returns-bytes) lets a successful check authorize that read. A later cancellation cannot revoke it. The server checks the connection again when [the handler returns](../src/csharp/HttpRequestBody.cs). Caller memory must remain valid until the operation completes.

```mermaid
sequenceDiagram
    participant H as Handler
    participant R as Reader
    participant B as Caller buffer
    H->>R: Read the last two bytes
    R->>R: Check token and elapsed time
    R->>B: Request destination span
    B->>R: Cancel host and return span
    R->>B: Copy bc
    R->>H: Return 2
    H->>R: Attempt a 200 response
    R->>R: Observe cancellation and retire
```

[RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) makes the framing distinction important. Reading the last data in a chunk still leaves the delimiter, zero chunk and trailer section. The handler cannot see the trailers yet. The live control drains that framing before allowing reuse under [§9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3). A separate cut waits for the final byte of the trailer section. Success there returns zero and exposes the trailers without touching the destination. HTTP does not prescribe how a C# cancellation token arbitrates a memory copy.

## How could another check make the result worse?

In a temporary build we [sampled cancellation again after copying](../evidence/check-read-publication.py). The bytes were visible but the caller lost the count. A socket observer could still see a perfectly quiet connection.

| Evidence | What it checks | What it leaves open |
|---|---|---|
| [25 public C# schedules](../tests/library/csharp/ReadPublicationChecks.cs) | Inline and suspended reads, sentinel bytes, count, completion, trailers, handler order, attempted writes and outcomes. A custom memory manager cancels in GetSpan. | Normal destinations, one upload and one queued request. No arbitrary runtime scheduling proof. |
| [Lean](../lean/ReadPublication.lean) | The compiled cancellation and time tests meet the guard assumption. In the model, copying in any number of parts preserves the earlier prefix and the count. Cancellation blocks later output. | The proof assumes correct extraction, decoded slices, ordinary memory and a faithful event mapping. It covers data publication. Trailer delivery is tested separately. |
| [TLA+](../tla/README.md#can-cancellation-undo-a-read-that-already-has-permission) | TLC checked 64 distinct states. Removing the stable grant rule lets the revoked result pass the other checks. The counterexample replays in the destination schedules. | One cancellation through handler return. Progress assumes fair work, a returning transport and a cooperating handler. |

The model and observer cover the .NET 11 pull API. Blood and native Rattle have different callback and cancellation boundaries.

## Reproduce

From the repository root, use the pinned .NET 11 SDK, Lean and TLC.

```sh
source env.sh
dotnet build verification/inspect -c Release
python evidence/check-read-publication.py
python conformance/check.py --lean
python conformance/check.py --tlc ../scratch/tla2tools.jar
```
