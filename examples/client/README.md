# Send a request on an HTTP/1.1 connection

Start a [server example](..) on port 8080. Pick any client below, including a different language. Each sends a GET and a HEAD on one TCP connection. The programs print the status and decoded length before each body. HEAD reports zero body bytes even when its Content-Length describes the GET.

```sh
dotnet run --project examples/client/csharp -c Release -- 8080 paths GET / HEAD /
(cd examples/client/blood && blood build -o client && ./client 8080 paths GET / HEAD /)
(cd src/rattle && bazel build :client_example && bazel-bin/client_example 8080 paths GET / HEAD /)
```

The caller connects to the chosen peer and supplies its HTTP authority. The connection owns the transport. Keep request buffers stable until the send finishes. Each successful send returns a complete, buffered final reply with ordered headers, decoded bytes and a separate ordered trailer list.

## Pipeline a batch

Use a pipeline when a later request can be sent before the earlier response arrives. These examples assume an established connection. Each submits two requests before waiting for either response. The first reply belongs to HEAD even if the server sends 103 Early Hints first.

### C# on a connected stream

```csharp
await client.PipelineAsync([new("HEAD", "/"), new("GET", "/")], (reply, token) =>
{
    Console.WriteLine($"{reply.StatusCode} {reply.Body.Length}");
    return ValueTask.CompletedTask;
}, cancellationToken);
```

[PipelineAsync](../../src/csharp/ClientPipeline.cs) awaits the callback before delivering the next reply. Throwing or cancelling during delivery retires the connection.

### Blood on a connected descriptor

```blood
let batch: Vec<wire.ClientRequest> = [
    wire.ClientRequest { method: "HEAD", target: "/" },
    wire.ClientRequest { method: "GET", target: "/" },
]
let statuses: Vec<u16> = []
let complete = wire.ClientConnection.pipeline(mut client, batch, |reply: wire.Response| -> bool {
    statuses.push(reply.status)
    true
})?
```

The [callback](../../src/blood/pipeline.blood) borrows a response. Return false to stop. Check both the I/O result and the returned Boolean. The caller still owns the connection and must close it when finished.

### Native Rattle on a connected transport

```rust
let batch = [ClientRequest::new("HEAD", "/"), ClientRequest::new("GET", "/")];
client.pipeline(&batch, |reply| {
    println!("{} {}", reply.status, reply.body.len());
    Ok(())
})?;
```

[Rattle](../../src/rattle/src/connection.rs) transfers the response to the callback. An error stops delivery. As in Blood, the callback is synchronous and must bound its own work.

### Limits and recovery

All three validate the complete batch before the first write. The defaults allow 16 requests and 64 KiB of serialized heads **in total**. Set `MaxPipelineRequests` in C# or `max_pipeline_requests` in Blood and Rattle. Zero disables the API. Rattle callers constructing every `ClientOptions` field must supply the new limit or use `..ClientOptions::default()`. Only bodyless GET, HEAD and OPTIONS are eligible. Use a separate operation for uploads or a protocol switch.

The callback sees one buffered final at a time, including 4xx and 5xx responses. Keep a count of successful deliveries. After an interrupt the server may have processed requests you have no reply for. The libraries never replay them automatically. Check `CanSend` or `can_send` before the next operation. [Why a complete batch can still retire the connection](../../spec/CLIENT-PIPELINE.md).

## HTTPS

All three have it, on Linux x64. In Rattle it is an option. Build [the library below them](../../src/tls) first. In C#, pass `ClientTls.To` to a pool, or put TLS on a tunnel through a proxy yourself:

```csharp
await using var pool = new ClientPool("api.test", ClientTls.To("api.test", 443));

var tls = new ClientTls("api.test");   // Keep it. It remembers sessions.
var tunnel = await proxy.OpenTunnelToAsync("api.test:443");
await using var client = new ClientConnection(await tls.OverAsync(tunnel.Stream), "api.test");
```

In Blood, depend on `src/tls` with `allow_ffi: true` and open the connections under its layer:

```blood
let tls = https.ClientTls.new("api.test", https.TlsOptions {})?   // Keep it. It remembers sessions.
defer { tls.release() }
provide { https.Https(tls) } {
    // Any ClientPool or ClientConnection to api.test, with ClientOptions { secure: true }.
}
```

`main` provides `https.Library`. To go through a proxy, set `TlsOptions.tunnel` to a [tunnel handshake](#adding-fields-to-a-handshake) and dial the proxy in your `ClientOrigin`.

In Rattle, depend on [`//tls:http11_tls`](../../src/tls/README.md#how-does-rattle-use-it). Your program then calls foreign code and has [no verdict](../../spec/TLS.md#what-do-we-choose).

```rust
let to = ClientConnect::new("api.test", 443, ClientConnectOptions::default())?;
let tls = ClientTls::new("api.test", None)?;   // Keep it. It remembers sessions.
let pool = ClientPool::new("api.test", options, move || tls.over(to.open()?, Duration::from_secs(10)))?;
```

`over` takes any `TcpStream`. After a tunnel handshake, `into_transport` gives you the one below. `tls.async_pool("api.test", to, options)` makes the pool that holds no thread for a request. It has no tunnels.

The certificate and the name are always checked, against the system's roots or those you pass. A failed handshake is an [Unopened](../../spec/CLIENT-POOL.md#is-it-safe-to-send-again) failure of the pool: no request was sent. [What it does and does not do](../../spec/TLS.md).

For many hosts at once, use [`Tls` in `ClientHostsOptions`, or `ClientHosts.secure`](../../spec/CLIENT-HOSTS.md#can-it-speak-https).

## Closing after the last request

Set `Close = true` in C#, `close: true` in Blood or `request.close = true` in Rattle on the last request you will send. The client writes `Connection: close`, reads the final response, ends the connection and refuses another send. The server can then free the connection without waiting for its idle limit. In a pipeline only the last request may carry it. Rattle struct literals now require `close: false` for other requests. The constructor supplies that default. [What the option does and does not cover](../../spec/CONNECTIONS.md#how-does-a-caller-say-that-a-request-is-the-last).

## Sending a request through a forward proxy

Connect to the proxy and give the client its default authority, such as `proxy.test:8080`. For an ordinary cleartext HTTP request, pass the origin host and optional port separately from the path. Set this property only on requests that should use absolute-form.

**.NET 11**

```csharp
var request = new ClientRequest("GET", "/items?id=7") { ForwardAuthority = "origin.test:8081" };
var response = await client.SendAsync(request);
```

**Blood**

```blood
let request = wire.ClientRequest {
    method: "GET", target: "/items?id=7", forward_authority: .Some("origin.test:8081"),
}
let response = wire.ClientConnection.send(mut client, request)?
```

**Native Rattle**

```rust
let mut request = ClientRequest::new("GET", "/items?id=7");
request.forward_authority = Some("origin.test:8081");
let response = client.send(&request)?;
```

All three write `GET http://origin.test:8081/items?id=7 HTTP/1.1` followed by `Host: origin.test:8081`. A subsequent request with the property unset uses the connection default. Rattle struct literals now require `forward_authority: None` for direct requests. The constructor supplies that default.

Use `OPTIONS` with target `*` for a [server-wide request](../../spec/TARGETS.md#why-does-a-trailing-slash-matter). Keep percent escapes in the path. Supply neither a URL nor user information in the authority. A bad destination rejects the whole pipeline before the first write. The client never connects to the named origin on your behalf. Choose a trusted transport and decide which application headers are appropriate for each destination. For a tunnel, use CONNECT separately.

## Choosing a tunnel destination

If a connection already has a default authority, supply a destination just for CONNECT. Start after all previous responses have completed and the connection is reusable. For example, a client connected to `proxy.test:8080` can request a tunnel to `origin.test:443`.

| Library | Call | Optional setting on ClientOptions |
|---|---|---|
| C# | `await client.OpenTunnelToAsync("origin.test:443", cancellationToken)` | `AllowConnectClose = true` |
| Blood | `wire.ClientConnection.open_tunnel_to(move client, "origin.test:443")?` | `allow_connect_close: true` |
| Native Rattle | `client.open_tunnel_to("origin.test:443")?` | `allow_connect_close: true` |

Keep the setting off unless you have a [known proxy that marks successful tunnels as closing](../../spec/CONNECT.md). Rattle callers with a full options literal must add the field or use `..ClientOptions::default()`. The configured-authority methods below remain available.

A malformed destination leaves the previous authority usable. Blood returns the original client in `Invalid`. Once the attempt starts, the old client is spent even if the proxy refuses. After success, read and write only through the new owner.

A proxy with a login answers 407. Send `Proxy-Authorization` as a header of the request, or [of the handshake](#adding-fields-to-a-handshake). We tried [Squid, Apache and Tinyproxy](../../comparison/forward_proxies).

## Adding fields to a handshake

A WebSocket opening needs `Sec-WebSocket-Key`. A proxy with a login needs `Proxy-Authorization`. Make a handshake, add your fields to its `headers`, and read what came back. It is either the open stream or **the peer's whole refusal**, with its status, fields, body and trailers.

| Library | Offer one protocol | Open a tunnel | Send it |
|---|---|---|---|
| C# | `ClientHandshake.Upgrade("/chat", "websocket")` | `ClientHandshake.Tunnel("origin.test:443")` | `await client.HandshakeAsync(handshake, cancellationToken)` |
| Blood | `wire.ClientHandshake.upgrade("/chat", "websocket")` | `wire.ClientHandshake.tunnel(.Some("origin.test:443"))` | `wire.ClientConnection.handshake(move client, handshake)?` |
| Native Rattle | `ClientHandshake::upgrade("/chat", "websocket")` | `ClientHandshake::tunnel(Some("origin.test:443"))` | `client.handshake(&handshake)?` |

Without a destination a tunnel goes to the connection's own authority.

**A WebSocket opening in C#.** `key` is 16 random bytes in Base64, new for each connection. You check `Sec-WebSocket-Accept` and speak WebSocket on the stream ([RFC 6455 §4.1](https://www.rfc-editor.org/rfc/rfc6455#section-4.1)). The client only checks the HTTP switch.

```csharp
var opening = ClientHandshake.Upgrade("/chat", "websocket");
opening.Headers.Add(new("Sec-WebSocket-Key", key));
opening.Headers.Add(new("Sec-WebSocket-Version", "13"));
ClientHandshakeResult result = await client.HandshakeAsync(opening, cancellationToken);
if (result.Refusal is { } refusal) throw new IOException($"Refused with {refusal.StatusCode}");
await using ClientHandoff socket = result.Handoff!;
```

**A proxy login in Rattle.** After a 407, open a new connection to the proxy and try again with credentials for the scheme it named.

```rust
let mut request = ClientHandshake::tunnel(Some("origin.test:443"));
request.headers.push(("Proxy-Authorization".into(), credentials));
match client.handshake(&request)? {
    ClientHandshakeResult::Switched(channel) => serve(channel),
    ClientHandshakeResult::Refused(reply) if reply.status == 407 => login(&reply.headers),
    ClientHandshakeResult::Refused(reply) => fail(reply.status, &reply.body),
}
```

- **The client writes `Host`, `Connection` and `Upgrade`.** Your list may not name them, nor a field that frames a body. Such a list, a bad value or too many fields fail before anything is sent, and the connection stays usable. Blood returns it in `Invalid`.
- **A refusal ends the connection.** Its body counts against the same deadline and [the same limit](#download-into-a-destination) as any other reply. A broken or cut refusal is an error, or `Failed` in Blood, and never a refusal.
- **An Upgrade can also be ignored.** A server may answer the GET with a 200. That is a refusal too.

[One test](../../tests/library/client_handshake.py) holds all three to these rules.

## Download into a destination

Use these calls in place of the buffered send in each example. Provide a writable destination separate from the HTTP connection. Keep output private until the call completes and you have checked the status. A 404 can have a body. A framing error can leave [a partial or even full file](../../spec/DOWNLOAD.md).

| Client | Call | Successful result |
|---|---|---|
| C# | `await client.DownloadAsync(request, destination, cancellationToken)` | `ClientResponse` with an empty `Body` and a non-null `StreamedBytes` count |
| Blood | `wire.ClientConnection.download(mut client, req, write)?` | `.Some(ClientDownload)` with `bytes_written` |
| Native Rattle | `client.download(&ClientRequest::new("GET", "/"), &mut destination)?` | `ClientDownload` with `bytes_written` |

In C#, the destination is a `Stream`. The client awaits each write and leaves flushing and disposal to you. Blood calls a [function accepting a borrowed slice](../../tests/library/blood/window.blood) of type `[u8] -> bool`. Return true only after accepting the slice. Rattle takes a `Write` implementation and handles short writes. Both synchronous destinations must bound their own waits. The [limit of 16 MiB](../../spec/CLIENT-POOL.md#how-large-may-it-be) applies to downloads too, until you raise it.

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

### Stream a request in C#

Supply a readable stream instead of an in-memory body. The client leaves it open. This example also streams the response into a separate destination.

```csharp
var post = new ClientRequest("POST", "/echo")
{
    Upload = new ClientUpload(source),
    ExpectContinue = true
};
ClientResponse result = await client.DownloadAsync(post, destination, cancellationToken);
```

Omit the length to send chunks through EOF. Use `new ClientUpload(source, 1024)` to send exactly the next 1,024 bytes with Content-Length. An early EOF fails that exchange. You can also use `SendAsync` to buffer the response. Use Expect only when you know the source has content. A final reply during the wait leaves the source untouched.

To send a field you know only at the end, such as a digest, [announce it and supply it after the source ends](../../spec/UPLOAD-SOURCE.md#what-if-you-know-something-only-at-the-end).

```csharp
using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256); // Fed by your source as it is read.
post = post with
{
    Upload = new ClientUpload(source)
    {
        Trailers = new(["Content-Digest"], _ => new([
            new("Content-Digest", $"sha-256=:{Convert.ToBase64String(hash.GetHashAndReset())}:")]))
    }
};
```

**An unknown length means chunks, so use it only with a server that you know handles HTTP/1.1.** The client does not check. This holds for all three libraries. See [who knows](../../spec/UPLOAD-SOURCE.md#who-knows-that-the-server-speaks-http11).

Set `ClientOptions.MaxRequestBodyBytes` to [change the 16 MiB limit](../../spec/CLIENT-POOL.md#how-large-may-it-be). At that limit an unknown-length upload [reads one extra byte](../../spec/UPLOAD-SOURCE.md) to distinguish EOF from overflow. Wait for the call to complete before using the source again. Cancellation relies on cooperation from the source, destination and transport. An error can leave the source ahead of the bytes actually sent.

### Taking ownership of a stream

Supply a connected stream to the peer handling CONNECT. The authority identifies the **destination** and must include a port. For example, given a stream named `proxy` that is already connected to your chosen peer,

```csharp
await using var client = new ClientConnection(proxy, "origin.example:443");
await using ClientHandoff tunnel = await client.OpenTunnelAsync(cancellationToken);
Stream data = tunnel.Stream;
```

For a bodyless GET that proposes one protocol, use `await client.UpgradeAsync("/chat", "chat/Ab", cancellationToken)` on a connection to the origin. The name is case insensitive and the optional version is case sensitive. Both methods return the status, response headers and a duplex stream. Dispose the handoff when finished. Keep any enclosing socket alive until then.

Use the returned stream for all protocol bytes. The HTTP reader may have fetched some of them [with the switching head](../../spec/HANDOFF.md#what-if-the-first-byte-has-already-arrived). The stream serves those bytes before reading again. Use one reader and one writer. The exchanged protocol supplies its own deadlines. Neither operation performs TLS negotiation.

The connection stays usable after local validation fails before any attempted write. After writing begins, a refusal or failure retires the connection. These two methods report a refusal as an exception and discard its response body. To read it, or to send your own fields, use [HandshakeAsync](#adding-fields-to-a-handshake). There are no challenge retries or layered upgrades.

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

[send](../../src/blood/connection.blood) propagates I/O failures and returns `.None` on rejection. A failed exchange closes the connection. Still call `close`, which then does nothing. Use a Tasks provider such as `std.tasks.PoolTasks` for concurrent sends. The shared body reader currently requires the Stdio capability even when the response goes only to memory.

### Stream a request in Blood

Leave the request body empty. This example supplies one byte, then EOF. The source runs on a scoped worker. Use shared state suitable for that worker, as in the [binary echo test](../../tests/library/blood/source.blood).

```blood
let req = wire.ClientRequest { method: "POST", target: "/echo" }
let sent = std.sync.Atomic.new(0u64)
let .Some(reply) = wire.ClientConnection.upload(mut client, req, .None,
    |mut data: std.bytes.Bytes, window: u64| -> bool {
        if sent.load(.Acquire) == 0 {
            data.push_byte(97)
            sent.store(1, .Release)
        }
        true
    }, write)? else { return 1 }
```

Supply a destination `write` of type `[u8] -> bool`. The source gets an empty buffer and a positive window. Append at most that many bytes. Return true with an empty buffer at EOF or false on failure. Use `.Some(n)` for an exact prefix. A successful reply reports the decoded response length in `bytes_written`.

To send a field you know only at the end, such as a digest, [announce it and supply it after the source ends](../../spec/UPLOAD-SOURCE.md#what-if-you-know-something-only-at-the-end). Fill the empty list and return true, or return false to fail the upload.

```blood
let .Some(reply) = wire.ClientConnection.upload_with_trailers(mut client, req, read, ["X-Checksum"],
    |mut fields: Vec<wire.Field>| -> bool {
        let field = wire.Field { name: std.bytes.Bytes.new(), value: std.bytes.Bytes.new() }
        field.name.push_str("X-Checksum")
        field.value.push_str("abc")
        fields.push(move field)
        true
    }, write)? else { return 1 }
```

### Taking ownership in Blood

For CONNECT, open a stream to your proxy. Set the destination authority, including the port, on the new client. The example closes an invalid local request immediately. You can also correct the request and retry with `original`.

```blood
let client = wire.ClientConnection.new(move peer, "origin.test:443", wire.ClientOptions {})
let result = wire.ClientConnection.open_tunnel(move client)?
match move result {
    .Invalid(original) => { wire.ClientConnection.close(move original)?; return 1 },
    .Refused(cleanup) => {
        if cleanup is .Some(e) { fail e }
        return 1
    },
    .Switched(channel) => {
        defer { wire.ClientHandoff.close(move channel) ?? () }
        let received = std.bytes.Bytes.new()
        let count = wire.ClientHandoff.read(channel, mut received, 1024)?
        std.sys.Stdio.write_out(received.view_range(0, count))?
    },
}
```

If you matched `.Refused` in an earlier version, **change the pattern to `.Refused(cleanup)`**. A `.Some(e)` means the switch was refused and the close also failed. The example propagates that error. A caller that needs both facts should record the refusal first. See [why cleanup is separate](../../spec/SWITCH-FAILURE.md).

This read assumes a peer that speaks first. For a bodyless GET to an origin, use `wire.ClientConnection.upgrade(move client, "/chat", "chat/Ab")?` instead. The offer is one protocol with an optional case-sensitive version. The call consumes the HTTP handle. A transport error closes the descriptor and propagates the error. Refusal closes it and discards the body. To read it, or to send your own fields, use [handshake](#adding-fields-to-a-handshake). On success the [channel](../../src/blood/client_handoff.blood) exposes the status and final headers and drains any read-ahead first.

`read` appends up to the requested limit. A zero limit leaves the channel untouched. `write` sends a byte slice, and `shutdown_write` half-closes the transport. Use one reader and one writer. Each operation gets a fresh `exchange_timeout_ms` budget. See the [concurrent echo](../../tests/library/blood/handoff.blood) for a scoped writer and the [status 299 experiment](../../spec/HANDOFF.md#what-did-841-handoff-tests-miss) for the proof boundary.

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

### Stream a request in Rattle

Use a source implementing `Read + Send` and a separate `Write` destination. For example, with the connection above and two open files,

```rust
let req = ClientRequest::new("POST", "/echo");
let body = http11::ClientUpload { source: &mut input, length: None, trailers: None };
let reply = client.upload(&req, body, &mut output)?;
println!("{} {}", reply.status, reply.bytes_written);
```

Use `Some(n)` to send exactly the next `n` bytes. With `None` the [writer](../../src/rattle/src/source.rs) reads through EOF and sends chunks. The [binary echo test](../../src/rattle/checks/source.rs) checks the cursor and reuses the connection.

To send a field you know only at the end, such as a digest, [announce it and supply it after the source ends](../../spec/UPLOAD-SOURCE.md#what-if-you-know-something-only-at-the-end).

```rust
let mut read = || Ok(vec![("X-Checksum".to_owned(), b"abc".to_vec())]);
let trailers = http11::ClientTrailers { names: &["X-Checksum"], read: &mut read };
let body = http11::ClientUpload { source: &mut input, length: None, trailers: Some(trailers) };
```

Both Blood and Rattle expose `ClientOptions.max_request_body_bytes` to [change the 16 MiB limit](../../spec/CLIENT-POOL.md#how-large-may-it-be). An unknown length allows [one extra read of one byte](../../spec/UPLOAD-SOURCE.md) at the limit. Bound the wait inside both callbacks. A transport deadline cannot interrupt application code.

### Taking ownership in Rattle

Given a fresh connection to an origin that understands your protocol, propose one name with an optional version. Here the application protocol expects a ping and a four-byte reply.

```rust
use std::io::{Read, Write};

let mut channel = client.upgrade("/chat", "chat/Ab")?;
drop(client);
channel.write_all(b"ping")?;
channel.flush()?;
let mut reply = [0; 4];
channel.read_exact(&mut reply)?;
```

For CONNECT, supply a stream connected to the proxy and pass the **destination** including its port as the authority to `ClientConnection::new`. Then call `client.open_tunnel()?`. Both methods return [ClientHandoff](../../src/rattle/src/client_handoff.rs) with public `status` and `headers`. The original buffered reader moves into the channel. Use `channel.writer()?` for a separate write handle and `channel.shutdown_write()?` to finish sending. Drop both handles when finished. The configured read timeout applies afresh after the handshake.

An invalid local offer leaves HTTP available. Once writing starts the HTTP connection is consumed, including on refusal. A refused switch returns an error and discards the response. To read it, or to send your own fields, use [handshake](#adding-fields-to-a-handshake). These methods support a single layer, with no challenge retry or TLS negotiation.

### Bring your own transport

For deterministic tests each library can accept a scripted stream. Use a [duplex Stream](../../tests/library/csharp/WindowProbe.cs), a [Blood network layer](../../tests/library/blood/window.blood) or a [Rattle ClientTransport](../../src/rattle#client-transports). Run the [same read schedules](../../tests/library#eof-and-client-reuse) across all three. The transport only supplies bytes and read results. The connection still runs the library's HTTP parser.

## When to close a switched connection

The new protocol owns completion. If you expect a fixed echo, read while writing and wait for the full echo before shutting down the write side. Some proxies can close both directions on FIN. If your peer needs EOF to frame a reply, waiting first can deadlock. Check [the two-byte experiment](../../spec/UPGRADE-RELAY.md) against the intermediary you deploy.

## When can the caller send again?

This section is about one connection. A [pool](../../spec/CLIENT-POOL.md) tells you with every failure [whether the request may have been sent](../../spec/CLIENT-POOL.md#is-it-safe-to-send-again).

Use `CanSend` in C# and `can_send` in Blood and Rattle. The result describes local state. The peer can still close between requests. Invalid local requests fail before writing. Once writing begins, failure is terminal. A closing response can succeed while disallowing another send. No automatic retry occurs.

| Choice | Current public profile |
| --- | --- |
| Requests | Origin-form targets and OPTIONS *. The library generates Host and chooses Content-Length or chunked framing when needed. It reserves framing and connection fields, so a request cannot say `Connection: close` ([#226](https://github.com/davidfowl/wirelab/issues/226)). GET, HEAD, TRACE, DELETE and OPTIONS require an empty body here. |
| Bounds | 16 MiB decoded body unless [raised for a stream](../../spec/CLIENT-POOL.md#how-large-may-it-be), 100 fields per head, 64 KiB head, 8192 bytes per line before CRLF. ClientOptions permits 16 interim responses by default. |
| Timing | C# and Blood default to 30 seconds per exchange with cooperative enforcement. Rattle defaults to a 30-second read phase and a 30-second socket write timeout per operation. Connection establishment belongs to the caller. |
| Completion | A folded field line fails the exchange ([why](../../spec/NOT-SUPPORTED.md#refused-in-a-reply)). A 103 preserves the method. A 205 must finish framing and decode to zero bytes. A close-delimited reply ends at orderly EOF. A reported read error leaves it incomplete. A buffered suffix without an outstanding request prevents reuse. The reader cannot account for unseen bytes still in the kernel. |

### Waiting for 100 Continue

To see a grant followed by reuse, replace `8080 paths GET / HEAD /` in any command above with `8080 expect POST /echo GET /`. The example enables Expect only on the POST. It prints `ready` or `closed` after each response.

| Library | Opt in on a nonempty request | Configure the wait on ClientOptions |
| --- | --- | --- |
| C# | `new ClientRequest("POST", "/echo", bytes) { ExpectContinue = true }` | `ContinueTimeout` as a TimeSpan |
| Blood | Set `expect_continue: true` in the [ClientRequest initializer](blood/main.blood) | `continue_timeout_ms` in milliseconds |
| Rattle | Set `request.expect_continue = true` and `request.body = bytes` | `continue_timeout` as a Duration |

The default wait is one second. A 103 leaves that deadline intact. A complete acceptable 100 releases the body. Silence between heads can also release it. A partial head uses the ordinary read deadline. The same interim limit applies across the whole exchange, including late grants. A final response received while waiting suppresses the body and ends reuse. The caller decides whether to retry a 417. See the [two exchanges that return the same 200](../../spec/CONNECTIONS.md#what-if-the-reply-arrives-before-the-upload-starts).

### See Early Hints as they arrive

A server can send `103 Early Hints` while it prepares the page. A hint is only useful before the final reply, so give the client a function to call for each one. The client calls it with the status and the fields, in order, and waits for it before it reads on.

```csharp
var page = new ClientRequest("GET", "/")
{
    OnInterim = (hint, token) =>
    {
        foreach (var field in hint.Headers) Console.WriteLine($"{hint.StatusCode} {field.Name}: {field.Value}");
        return default;
    }
};
```

```blood
let reply = wire.ClientConnection.send_observed(mut client, req, |status: u16, fields: Vec<wire.Field>| -> bool {
    count += fields.len()
    true
})?
```

```rust
let show = |status: usize, fields: http11::Fields| { println!("{status}: {} fields", fields.len()); Ok(()) };
req.interim = Some(&show);
```

Every interim reply is reported, a 100 too. In a pipeline each one goes to the request that owns it. In Blood use `pipeline_observed`, and `transfer_observed` for uploads and downloads. To give up, throw, return false or return an error. The connection then closes.

**The fields are advice.** They never appear in the final reply, which [can say something else](https://www.rfc-editor.org/rfc/rfc8297#section-2). Keep the function short, because the time it takes counts against the exchange. The async pools of Blood and Rattle do not offer this.

### When the origin answers during an upload

The library starts reading while a body write is pending. A 103 or an early 200 lets the upload continue. On a 4xx or 5xx in this concurrent path, the library stops transmitting, finishes reading the response and retires the connection. Even an error must be fully framed to reach the caller. If the body went out immediately, ordinary response persistence rules apply. See the [decision and experiment](../../evidence/DUPLEX.md#public-client-connections).

- C# requires a stream that supports one read and one write concurrently and honors cancellation. A NetworkStream can half-close the TCP socket. With a general stream, cancellation alone cannot signal FIN. A peer waiting for FIN can still exhaust the deadline.
- Blood needs the Tasks effect and a task provider. For a buffered request its first vectored send can include content. A scoped writer resumes at the first unsent byte.
- For a buffered request Rattle tries one nonblocking body write. A short send requires a cloned socket descriptor and one scoped writer thread until the exchange finishes.

The request head must be written before this monitoring starts. For streaming uploads Blood and Rattle start a scoped writer for a nonempty or unknown length and wait for it to exit before returning. All three public clients allow one outstanding request. Both public roles support [scoped protocol switches](../../spec/HANDOFF.md). The public connection performs no DNS selection, TLS negotiation or pooling.

## Repeat the checks

Build the [examples and library test adapters](../../tests/library#client-and-server-pairs), then run `python -m tests.library.clients` for [nine pairs](../../tests/library/clients.py). Use the [portable kit](../../conformance#client-library-adapter) to test a fourth implementation against an independent origin.

```sh
for profile in client client-api duplex expect; do
  python conformance/run.py --port 0 "$profile" -- dotnet examples/client/csharp/bin/Release/net11.0/ClientExample.dll '{port}'
  python conformance/run.py --port 0 "$profile" -- examples/client/blood/client '{port}'
  python conformance/run.py --port 0 "$profile" -- src/rattle/bazel-bin/client_example '{port}'
done
```

[Lean](../../lean/ClientReuse.lean) proves an event-level rule for one outstanding request. The [sample adapter](../../conformance/ClientAdapter.lean) shows how to check a client's state transitions. Connecting a transport reader to those events still needs independent evidence.
