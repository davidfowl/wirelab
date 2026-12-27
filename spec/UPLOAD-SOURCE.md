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

[RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) determines framing. A fixed body ending early is incomplete. With [chunked framing](https://www.rfc-editor.org/rfc/rfc9112#section-7.1), writing the zero chunk would tell a peer that the body ended normally. The client emits it only after observing EOF and accepting the body. An empty read on a positive-length source request means EOF for all three source APIs.

The RFC leaves the source cursor to the library. We borrow exactly a prefix for Content-Length. With an unknown length, each read is bounded by the remaining budget and the available buffer. At the limit we ask for one byte. EOF permits completion. A byte means overflow, and we cannot put it back into a general stream. This policy applies even at a zero-byte limit.

A failing transport or cancellation can leave a **whole pending slice** consumed from the source. The one-byte rule describes the overflow check only. Never assume that a failed upload can be retried from the current cursor.

## Who knows that the server speaks HTTP/1.1?

[RFC 9112 §6.1 and §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.1) forbid a client to send chunks unless it knows that the server handles HTTP/1.1. The RFC gives two examples of that knowledge: configuration by the user, and the version of an earlier reply.

**Here the caller is the source.** Choosing an upload of unknown length states that the server handles HTTP/1.1, and the client sends chunks even in the first request on a connection. It does not look at an earlier reply. If you do not know the server, find the length first. A known length always goes out as `Content-Length`.

A server that does not know the coding can take the chunk sizes for content, or wait for a body that never ends. The client cannot see this before it sends.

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

## What if you know something only at the end?

You stream a file and want to send its digest. You cannot put it in the header section, because you have not read the file yet. Reading it twice, or holding it in memory, defeats the point of streaming. A **trailer** is a field that follows the content.

```
POST /files HTTP/1.1
Host: example.org
Transfer-Encoding: chunked
Trailer: Content-Digest

5
hello
0
Content-Digest: sha-256=:LPJNul+wow4m6DsqxbninhsWHlwfp0JecwQzYpOLmCQ=:

```

The caller names the fields before the upload, and the client writes them in [`Trailer`](https://www.rfc-editor.org/rfc/rfc9110#section-6.6.2). When the source ends, the client asks the caller for the values. That happens once, and never after a refusal or a failed read.

**What if a value is wrong?** By then the server has the whole file. The client still holds the last chunk, so it stops there and closes the connection. The server sees an upload that was cut short, never a complete request. The client checks the whole section before it sends any of it.

| The caller | What happens |
|---|---|
| Names a field outside `X-`, `Content-Digest`, `Repr-Digest` and `Server-Timing`, or names one twice | Refused before the client sends a byte. The connection stays usable. |
| Asks for trailers with a known length | Refused. [Trailers need chunks](https://www.rfc-editor.org/rfc/rfc9112#section-7.1.2). In Blood you cannot write it. |
| Leaves out a field it named, or sends it twice | Sent as given. `Trailer` says which fields might come. |
| Returns a field it did not name, a line break in a value, over 100 fields or over 64 KiB | No last chunk. The connection closes. |

The names are the ones our servers [send in a response](RESPONSE-TRAILERS.md). [RFC 9110 §6.5.1](https://www.rfc-editor.org/rfc/rfc9110#section-6.5.1) lets a sender use a trailer only if the definition of the field permits it. We know that for the three named fields. What an `X-` field means is between you and your server.

**Do not depend on a trailer arriving.** A server or a proxy [may drop it](https://www.rfc-editor.org/rfc/rfc9110#section-6.5.1). If the upload is useless without the field, send it in the header section.

The [shared test](../tests/library/upload_trailers.py) compares every byte from all three clients and delivers trailers to a handler on all three servers. The [altered builds](../evidence/check-upload-trailers.py) remove nine checks from each client, one at a time. The test catches all 27.

## What if the contract forgets a byte?

[Blood](../src/blood/client_upload.blood) passes the application a byte buffer and a maximum count. [Rattle](../src/rattle/src/source.rs) lends a slice of that size to a reader. Both start a scoped writer for a nonempty or unknown-length source after permission. A refusal can signal the writer to stop. A callback already running must return before the caller gets control back. Both libraries also cap chunk framing overhead, so very short reads can exhaust that budget before reaching the payload limit.

Try changing the read at the limit from one byte to two. The [native Rattle experiment](../evidence/check-native-grant.py) runs that same implementation against two contracts.

| Contract at zero remaining bytes | Rattle verifies the changed implementation | Lean proves the contract specifies the required read |
|---|---|---|
| Fixed must stop, chunked must ask for one | No | Yes |
| Only fixed must stop | Yes | No |

Both contracts still determine the read for a positive remaining budget. The second leaves the overflow case unspecified. A proof of the implementation against that contract can succeed while the caller loses a byte. The [independent Lean check](../lean/SourceReadNative.lean) asks whether satisfying the translated clauses is equivalent to returning the required count for every positive buffer size. It also checks a model of the [matched Blood LLVM function](../verification/ir/source_window.template). Changing the probe in a temporary copy of the IR breaks the Blood check.

These are local decisions. The caller could still pass a stale budget, call the source twice or fail to join a worker. The translation, IR recognition, compilers, runtimes and transport remain trusted.

## How do we know?

* [The portable Lean contract](../lean/SourceRead.lean) bounds the requested window. Across any finite sequence of successful slice writes, the source cursor advances with the payload except for the single overflow byte. The trace assumes a conforming source, the reported remaining budget, and termination on overflow. It excludes transport write failures and cancellation.
* [The .NET check](../lean/SourceReadIL.lean) recognizes the complete 16-byte Release CIL decision for nonnegative arguments. It proves the modeled decision satisfies the contract exactly when the EOF probe width is one. This leaves the async caller, framing, runtime and source outside that proof.
* [A temporary build](../evidence/check-source-read.py) changes the probe to two. Both builds must produce exactly the same outgoing bytes and fail. Only the original passes the cursor assertion and the Lean check.
* [Application tests](../tests/library/csharp/SourceChecks.cs) compare 200 complete wire images, check cancellation and refusal, and observe pending reads in C#.
* [Portable tests](../conformance#how-far-can-a-client-read-from-an-upload) compare the exact request, source cursor, response length and reuse decision in 67 schedules per client. The [nine client/server pairs](../tests/library/clients.py) also exercise real loopback sockets. Each connection carries four 262,171-byte echoes across both framing choices and both Expect settings, followed by a GET. These example handlers buffer the input. The [server reader checks](REQUEST-END.md) exercise the .NET streaming overload separately.

[C#](../examples/client#stream-a-request-in-c) · [Blood](../examples/client#stream-a-request-in-blood) · [Rattle](../examples/client#stream-a-request-in-rattle) · [Measure CPU and memory](../bench/SOURCES.md) · [Measure allocation](../bench/csharp#client-upload-sources) · [Build examples and adapters first](../tests/library#client-and-server-pairs)

```sh
dotnet build verification/inspect -c Release
dotnet build tests/library/csharp -c Release
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll client
python evidence/check-source-read.py
python evidence/check-source-native.py
python evidence/check-native-grant.py --outbound
python -m tests.library.clients
python -m tests.library.upload_trailers
```
