# Which byte still belongs to the application?

A source contains `abcd`. Give a client permission to send two bytes. When it returns, which byte can the caller read next?

That depends on what **two** means. A fixed length tells the client exactly where to stop. A maximum on an unknown-length body tells it how much it may send. After two bytes it still needs to distinguish EOF from a longer source.

| Request | Bytes removed from source | Body bytes on the wire, including framing | Result | Next source byte |
|---|---|---|---|---|
| Content-Length 2 | `ab` | `ab` | Request complete | `c` |
| Chunked, limit 2 | `abc` | `2\r\nab\r\n` | Rejected | `d` |
| Same request with a deliberately larger probe | `abcd` | `2\r\nab\r\n` | Rejected | EOF |

The table assumes the source fills each requested slice and the transport accepts it. Both rejected uploads send identical bytes, omit the last chunk and retire the connection. Only the caller sees the difference.

## HTTP rules and application policy

[RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) determines framing. A fixed body ending early is incomplete. With [chunked framing](https://www.rfc-editor.org/rfc/rfc9112#section-7.1), writing the zero chunk would tell a peer that the body ended normally. The client emits it only after observing EOF and accepting the body. An empty read on a positive-length source request means EOF by the Stream contract.

The RFC leaves the source cursor to the library. We borrow exactly a prefix for Content-Length. With an unknown length, each read is bounded by the remaining budget and the available buffer. At the limit we ask for one byte. EOF permits completion. A byte means overflow, and we cannot put it back into a general stream. This policy applies even at a zero-byte limit.

A failing transport or cancellation can leave a **whole pending slice** consumed from the source. The one-byte rule describes the overflow check only. Never assume that a failed upload can be retried from the current cursor.

## When can the reader start?

```mermaid
flowchart LR
    H[Write request head] --> E{Expect?}
    E -->|No| R[Read source]
    E -->|Yes| W[Wait for permission]
    W -->|103| W
    W -->|100 or bounded silence| R
    W -->|Final| F[Return response without reading source]
    R -->|Data| B[Await frame write]
    B -->|More needed| R
    B -->|Fixed length reached| D[Finish request]
    R -->|Chunked EOF| Z[Write last chunk]
    Z --> D
    R -->|Overflow or short fixed body| X[Abort and retire]
```

The diagram covers normal sends, the Expect wait and source length errors. [RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1) governs the wait. Use Expect only for nonempty content. If the application promises content but supplies an immediately empty unknown-length source, the client aborts after permission.

The [concurrent reader](../src/csharp/ClientWire.cs) can receive a response while a source read or a write is suspended. A 4xx or 5xx on that path cancels the writer. A pending read must release its buffer before the exchange returns. The [source pump](../src/csharp/ClientUpload.cs) checks cancellation again after each read. If the producer fails first, the pump cancels the response read. This handles a [deadlock previously observed in the one-shot clients](../evidence/SOURCE-END.md). An application source that ignores cancellation can still hold the exchange open.

## How do we know?

* [The portable Lean contract](../lean/SourceRead.lean) bounds the requested window. Across any finite sequence of successful slice writes, the source cursor advances with the payload except for the single overflow byte. The trace assumes a conforming source, the reported remaining budget, and termination on overflow. It excludes transport write failures and cancellation.
* [The .NET check](../lean/SourceReadIL.lean) recognizes the complete 16-byte Release CIL decision for nonnegative arguments. It proves the modeled decision satisfies the contract exactly when the EOF probe width is one. This leaves the async caller, framing, runtime and source outside that proof.
* [A temporary build](../evidence/check-source-read.py) changes the probe to two. Both builds must produce exactly the same outgoing bytes and fail. Only the original passes the cursor assertion and the Lean check.
* [Application tests](../tests/library/csharp/SourceChecks.cs) compare 200 complete wire images, check cancellation and refusal, and stream to [each of the three servers](../tests/library/clients.py). Each connection carries four 262,171-byte echoes across both framing choices and both Expect settings, followed by a GET. The servers still buffer incoming requests.

[Use the C# API](../examples/client#stream-a-request-in-c) · [Measure allocation](../bench/csharp#client-upload-sources) · [Build all three example servers](../tests/library)

```sh
dotnet build verification/inspect -c Release
dotnet build tests/library/csharp -c Release
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll client
python evidence/check-source-read.py
python -m tests.library.clients
```
