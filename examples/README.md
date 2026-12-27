# Write a handler

Try the [task board and live job monitor](apps) for concurrent edits, conditional requests, incremental uploads and server-sent events in C#, Blood and Rattle.

Use the [live connection examples](live) to hold event streams and long polls open while publishing a message, echoing an upload or switching to a raw echo channel.

See the [C# blocking dependency example](blocking) for bounded admission, a 503 response when busy and a health check that stays responsive.

To make requests, see the [client examples](client). C#, Blood and Rattle include clients. C17 is server-only.

Choose an example in the [build table](../README.md#build-an-application). The commands there use loopback port 8080. The C17 example requires the port as its first argument.

| Language | Application | Library |
| --- | --- | --- |
| [C#](csharp) | [Program.cs](csharp/Program.cs) | [Http11](../src/csharp/Http11) |
| [Blood](blood) | [main.blood](blood/main.blood) | [wire](../src/blood/application.blood) |
| [Rattle or Rust](../src/rattle/examples) | [hello.rs](../src/rattle/examples/hello.rs) | [http11](../src/rattle/src/lib.rs) |
| [C17 on Linux](../src/c) | [example.c](../src/c/app/example.c) · [echo.c](../src/c/handlers/echo.c) | [listener.h](../src/c/core/listener.h) |

The Rattle example lives inside its Bazel module so it can depend on the library target directly.

```sh
curl --http1.1 http://127.0.0.1:8080/
curl --http1.1 -I http://127.0.0.1:8080/
curl --http1.1 --data-binary 'hello world' http://127.0.0.1:8080/echo
```

[Independent connections](../spec/CONNECTIONS.md) can invoke the same handler concurrently. Protect shared application state and keep locks outside socket I/O. Requests on a single connection run in order.

The handler receives a complete request with ordered fields, decoded body bytes and separate trailers. It selects a status, headers, body and optional trailers. The server writes the date, framing and connection fields, suppresses the body for HEAD and owns connection reuse. Invalid response metadata produces a single 500 and closes the connection.

Supply one entry per field, in order. The buffered response API reserves `Date`, `Content-Length`, `Transfer-Encoding`, `Connection`, `Trailer`, `Upgrade`, `Keep-Alive`, `TE`, `Proxy-Connection`, `Host` and `Expect` regardless of case. Reserving Host and Expect is a local restriction shared with the request writer. The [field guide](../spec/RESPONSE-FIELDS.md) explains what fits and how the three writers preserve repeated entries.

For HEAD, return the same representation as GET. The library uses its length and suppresses the body. Supply an empty body for 204, 205 and 304. The [response writer guide](../spec/OUTBOUND.md) explains the differences.

The echo handler adds `X-Observed-Note: yes` when it receives a separate trailer named `x-note` with the exact value `end`. This lets the [comparison](../comparison/boundary) check what reached the application without reflecting user input. A header with the same name has no effect.

These examples buffer the request and response. Choose a body limit appropriate for the application's memory budget. The request ceiling is 16 MiB and the connection ceiling is 1,000 requests. The [fixture programs](../docs/guide.md) exercise streaming, handoff and clients separately. See the [consumer tests](../tests/library) for observable behavior.

## Optional response trailers

Suppose a handler wants to send `X-Note: start` before the content and `X-Note: end` after it. Here `X-Note` is an application-defined field that permits trailers. The application can still use the response if the last note is lost.

[.NET 11 C#](../comparison/boundary/csharp/Program.cs)

```csharp
var response = new HttpResponse(200, "abc"u8.ToArray());
response.Headers.Add(new("X-Note", "start"));
response.Trailers.Add(new("X-Note", "end"));
return response;
```

[Blood](../comparison/boundary/blood/main.blood) uses the store application's `header` helper and mutable response.

```blood
header(mut res, "X-Note", "start")
res.body.push_str("abc")
let note = wire.Field { name: std.bytes.Bytes.new(), value: std.bytes.Bytes.new() }
note.name.push_str("X-Note")
note.value.push_str("end")
res.trailers.push(move note)
```

[Native Rattle](../src/rattle/examples/store.rs)

```rust
let mut res = Response::new(200, b"abc".to_vec());
res.headers.push(("X-Note".to_owned(), b"start".to_vec()));
res.trailers.push(("X-Note".to_owned(), b"end".to_vec()));
res
```

The [comparison stores](../comparison/boundary#reproduce-the-run) serve this example at `/control/tails/body`. Send both `Connection: TE` and `TE: trailers` on a GET to see the trailer. Omit them and the writer sends a length of three with only the initial note. Use `/control/tails/empty` to see the same distinction with zero content bytes. The [writer guide](../spec/RESPONSE-TRAILERS.md#when-does-a-handler-send-trailers) explains eligible field names, validation, status codes and size limits.
