# Send a request on an HTTP/1.1 connection

Start a [server example](..) on port 8080. Pick any client below, including a different language. Each sends a GET and a HEAD on one TCP connection. The programs print the status and decoded length before each body. HEAD reports zero body bytes even when its Content-Length describes the GET.

```sh
dotnet run --project examples/client/csharp -c Release -- 8080 paths GET / HEAD /
(cd examples/client/blood && blood build -o client && ./client 8080 paths GET / HEAD /)
(cd src/rattle && bazel build :client_example && bazel-bin/client_example 8080 paths GET / HEAD /)
```

The caller connects to the chosen peer and supplies its HTTP authority. The connection owns the transport. Keep request buffers stable until the send finishes. Each successful send returns a complete, buffered final reply with ordered headers, decoded bytes and a separate ordered trailer list.

## C# on .NET 11

```csharp
using Http11;
using System.Net.Sockets;

using var socket = new TcpClient();
await socket.ConnectAsync("127.0.0.1", 8080);
await using var client = new ClientConnection(socket.GetStream(), "127.0.0.1:8080");
var request = new ClientRequest("GET", "/");
request.Headers.Add(new("Accept", "text/plain"));
ClientResponse reply = await client.SendAsync(request);
Console.WriteLine($"{reply.StatusCode} {reply.Body.Length}");
```

[ClientConnection](../../src/csharp/ClientConnection.cs) accepts a readable, writable stream. Pass a cancellation token to `SendAsync`. An overlapping call fails. Cancellation during transport I/O retires the connection. [ClientWire](../../src/csharp/ClientWire.cs) writes the request head and body separately. The [complete application](csharp/Program.cs) also handles binary POST data.

## Blood

Inside a function with the [example's effects and providers](blood/main.blood), move the descriptor into the connection and close it on every exit.

```blood
let peer = std.sys.Net.connect(std.sys.SocketAddr.localhost(8080), .None)?
let client = wire.ClientConnection.new(move peer, "127.0.0.1:8080", wire.ClientOptions {})
defer { wire.ClientConnection.close(move client) ?? () }
let req = wire.ClientRequest { method: "GET", target: "/" }
let .Some(res) = wire.ClientConnection.send(mut client, req)? else { return 1 }
std.sys.Stdio.write_out(res.body.view_of())?
```

[send](../../src/blood/connection.blood) propagates I/O failures and returns `.None` on rejection. A failed exchange leaves the connection unusable. The shared body reader currently requires the Stdio capability even when the response goes only to memory.

## Native Rattle

```rust
use http11::{ClientConnection, ClientOptions, ClientRequest};
use std::net::TcpStream;

let authority = "127.0.0.1:8080";
let peer = TcpStream::connect(authority)?;
let mut client = ClientConnection::new(peer, authority, ClientOptions::default())?;
let reply = client.send(&ClientRequest::new("GET", "/"))?;
println!("{} {}", reply.status, reply.body.len());
```

[send](../../src/rattle/src/connection.rs) needs exclusive access. A partial write or a failed read drops the socket. The [example](../../src/rattle/examples/client_example.rs) links the native library and reads the result as a `Response`.

## When can the caller send again?

Use `CanSend` in C# and `can_send` in Blood and Rattle. The result describes local state. The peer can still close between requests. Invalid local requests fail before writing. Once writing begins, failure is terminal. A closing response can succeed while disallowing another send. No automatic retry occurs.

| Choice | Current public profile |
| --- | --- |
| Requests | Origin-form targets and OPTIONS *. The library generates Host and any Content-Length. It reserves framing and connection fields. GET, HEAD, TRACE, DELETE and OPTIONS require an empty body here. |
| Bounds | 16 MiB decoded body, 100 fields per head, 64 KiB head, 8192 bytes per line before CRLF. ClientOptions permits 16 interim responses by default. |
| Timing | C# and Blood default to 30 seconds per exchange with cooperative enforcement. Rattle defaults to a 30-second read phase and a 30-second socket write timeout per operation. Connection establishment belongs to the caller. |
| Completion | A 103 preserves the method. A 205 must finish framing and decode to zero bytes. A close-delimited reply ends at EOF. A buffered suffix without an outstanding request prevents reuse. The reader cannot account for unseen bytes still in the kernel. |

These clients finish writing before reading. An origin that answers early and stops reading can stall an upload until timeout. Streaming, early-final handling, Expect, pipelining, CONNECT and Upgrade are outside this public API. Some have separate [protocol fixtures](../../src#protocol-fixtures). The public connection performs no DNS selection, TLS negotiation or pooling.

## Repeat the checks

Build all three server and client examples, then run `python -m tests.library.clients` for [nine pairs](../../tests/library/clients.py). Use the [portable kit](../../conformance#client-library-adapter) to test a fourth implementation against an independent origin.

```sh
for profile in client client-api; do
  python conformance/run.py --port 0 "$profile" -- dotnet examples/client/csharp/bin/Release/net11.0/ClientExample.dll '{port}'
  python conformance/run.py --port 0 "$profile" -- examples/client/blood/client '{port}'
  python conformance/run.py --port 0 "$profile" -- src/rattle/bazel-bin/client_example '{port}'
done
```

[Lean](../../lean/ClientReuse.lean) proves an event-level rule for one outstanding request. The [sample adapter](../../conformance/ClientAdapter.lean) shows how to check a client's state transitions. Connecting a transport reader to those events still needs independent evidence.
