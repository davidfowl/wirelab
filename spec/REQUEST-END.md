# The handler returned after one byte. Can we reuse the connection?

A client declares a three-byte POST, sends `a` and pauses. The handler has enough information to respond. If the server waits for `bc` before returning the response and the client waits for the response before sending `bc`, neither side can move.

Now change the timing. The client sends `abc` and the next GET together. The same handler still reads just `a`. The parser may already have received every byte it needs. Its next unread bytes are `bc`, even though the transport is ready for another read.

These situations look the same to the application. **A returned handler, a full input buffer and a complete request are three different events.**

## What does HTTP require?

[RFC 9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3) requires a server to read the whole request or close the connection after responding. [§6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) gives the fixed boundary. [§7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) puts the end of a chunked request after the trailer section. A zero chunk alone cannot establish that boundary. The [historical drain failure](../evidence/DRAIN.md) associated with CVE-2022-22720 illustrates why a read error must also rule out reuse.

The RFC gives us a choice. All three libraries make draining explicit. Returning early requests a response with Connection close. The ordinary buffered API still reads the whole request before dispatch. Socket teardown can discard late bytes after the response, without dispatching them.

| Bytes consumed by the reader | Application action | Result for an otherwise persistent connection |
|---|---|---|
| Fixed `a` out of `abc` | Return now | Respond and close immediately |
| Fixed `a` out of `abc` | Request a drain | Validate and discard `bc`, then allow reuse |
| Fixed `abc` | Return without another read | Exact length reached, allow reuse |
| All three decoded bytes of a chunked body | Return without reading the terminator | Respond and close |
| Zero chunk followed by EOF | Catch the read failure and return 200 | Send 400 and close |
| Complete trailer section | Return after EOF from the body reader | Allow reuse and expose trailers |

The last two rows distinguish transport EOF from a reader reporting the end of **one** request. Data delivered before that point is provisional. A file upload handler can stage an object and publish it once the reader completes. HTTP cannot roll back an application's earlier side effects.

## What does a handler own?

| Library | Get the next bytes | Finish without keeping the rest | Where trailers appear |
|---|---|---|---|
| [C#](../src/csharp/Http11#reading-a-request-as-it-arrives) | Await `ReadAsync` into application memory | Await `DrainAsync` | `Trailers` on the completed reader |
| [Blood](../src/blood#reading-a-request-as-it-arrives) | `.Read(n)` appends to the supplied buffer | `.Drain` | First `.End(fields)` transfers ownership |
| [Native Rattle](../src/rattle#reading-a-request-as-it-arrives) | `Read` into a borrowed slice | `drain()` | `trailers()` borrows the completed fields |

A read can fail after consuming part of a delimiter. All three servers remember that failure. Catching it, calling drain again or returning a successful response cannot turn it into a complete message. The body deadline applies across reads. Blood and Rattle require synchronous handlers to cooperate. Application storage falls outside the [buffered admission limit](CONNECTIONS.md#how-much-body-data-may-a-listener-admit).

## How do other servers handle unread data?

* [Kestrel](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpProtocol.cs#L792-L798) attempts consumption after disposing the application context, even on some closing connections. Its [HTTP/1 reader](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1MessageBody.cs#L51-L94) first tries available data and sets a separate timeout if it needs to wait.
* [Go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1535-L1551) considers a [256 KiB threshold](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1238-L1247) for unread data on its ordinary HTTP/1 path. The [small and large unread-body tests](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L2231-L2308) exercise both policies.

These are source comparisons. Our choice sacrifices potential reuse when the tail is already available. It avoids a hidden wait before an early final response. The application can opt into the wait under its existing deadline.

## Which checks distinguish the choices?

```mermaid
sequenceDiagram
    participant C as Client
    participant S as Server
    participant H as Handler
    C->>S: POST head, Content-Length 3
    S->>H: Dispatch
    C->>S: a
    S->>H: First byte
    alt Handler returns early
        H->>S: Response
        S->>C: 200, Connection close
    else Handler requests a drain
        H->>S: DrainAsync
        C->>S: bc followed by GET
        S->>H: Request complete
        H->>S: Response
        S->>C: 200
        S->>H: Next GET
    end
```

The [portable observer](../conformance#stream-a-request-into-a-handler) uses out-of-band handler events to decide when to send bytes. This catches accidental buffering even when both implementations eventually produce identical responses. [Controlled reads](../tests/library/csharp/RequestBodyChecks.cs) vary input width and the number of bytes the handler takes. They also try using a reader after the callback and returning during a suspended read. The connection must revoke access and wait for that read before releasing its input buffer.

[Lean](../lean/RequestEnd.lean) proves that consuming the exact encoded length from an ordered stream leaves the entire next message intact, regardless of segmentation. It also proves that a rule saying only “reuse implies complete” admits always closing. The stronger contract requires a complete, otherwise persistent exchange to remain eligible for reuse. Shutdown and subsequent transport errors can still end it.

The [Release CIL check](../lean/RequestEndIL.lean) connects that rule to the [close decision](../src/csharp/Application.cs) for both Boolean inputs. An [isolated rebuild](../evidence/check-request-end.py) reverses the completion test. Lean rejects the compiled decision and the socket observer detects the missing close signal. The proof assumes that the decoder supplies the right completion flag. It does not verify the async state machine, runtime, underlying transport or application code.

The [TLA+ model](../tla/RequestEnd.tla) checks publication, persistence and progress across one client, an ordered forwarder and one server. The [four counterexamples](../tla#when-the-handler-stops-reading) map to executable schedules.

### What does a passing proof miss?

Start with two requirements. Close if the peer already requested closure. Close if the message is incomplete. Now implement the decision as `return close` on **every** path. Native Rattle accepts it under those two clauses. The server never risks reusing an unfinished connection, but an ordinary pair of persistent requests stops after the first response.

Add the missing positive obligation from [the Rattle contract](../src/rattle/outbound/src/lib.rt).

```text
ensures { closing ≡ false → complete ≡ true → result ≡ 0 }
```

Here zero means this decision allows reuse. [Native Rattle](../evidence/check-native-grant.py) now rejects both always closing and ignoring completion. [Lean](../lean/RequestEndNative.lean) checks the translated clauses against the full decision in both directions. Removing the positive clause breaks this comparison even if the implementation stays unchanged.

For [Blood](../src/blood/request_body.blood), the [extractor](../evidence/check-request-end-native.py) checks the complete pre-optimization [LLVM function](../verification/ir/request_close.template), its copies and one call per emitted input handler. Lean checks the Boolean operation with the extracted XOR operand. Changing that operand from true to false in a temporary IR copy reverses the completion test. The comparison fails.

These are local results. The decoder must still establish that `complete` means the entire **encoded** body was consumed. The proof also assumes the caller supplies the right flags and honors the result. It stops before compiler optimization, scheduling, socket teardown and the application’s own effects.

## Reproduce

```sh
source env.sh
dotnet build verification/inspect -c Release
dotnet build tests/library/csharp -c Release
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll request-body
python conformance/request_body.py -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll --request-body
python evidence/check-request-end.py
(cd tests/library/blood && blood build -o checks)
(cd src/rattle && bazel build :handler_checks)
python conformance/request_body.py -- tests/library/blood/checks --request-body
python conformance/request_body.py -- src/rattle/bazel-bin/handler_checks --request-body
python evidence/check-request-end-native.py
python evidence/check-native-grant.py --outbound
python conformance/check.py --lean --tlc ../scratch/tla2tools.jar
```

[reuse.vigil](../vigil/models/reuse.vigil) and [framing.vigil](../vigil/models/framing.vigil) state as scenarios what must be kept and what forgotten between two requests on one connection. `vigil judge` accepts the marks of [C#, Blood and C17 on the four reuse schedules](../tests/framing/reuse/README.md) and of [four servers at every framing cut](../tests/framing/marks/README.md).
