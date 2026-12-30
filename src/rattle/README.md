# HTTP/1.1 in Rattle

Set [`ClientRequest.forward_authority`](../../examples/client#sending-a-request-through-a-forward-proxy) to the origin authority for one cleartext HTTP request through a forward proxy.

Use [`open_tunnel_to`](../../examples/client#choosing-a-tunnel-destination) to choose a CONNECT destination separately from the connection's default authority. A closing success response is refused by default.

Use [ClientConnection::handshake](../../examples/client#adding-fields-to-a-handshake) to add your own fields to a CONNECT or Upgrade, such as a WebSocket key or a proxy login, and to read the reply if the peer refuses.

The [client API](src/connection.rs) takes a connected TCP stream and accepts a single `ClientRequest` or a [bounded pipeline](../../examples/client#pipeline-a-batch). Use [upload](../../examples/client#stream-a-request-in-rattle) to [stream the request](src/source.rs) from a borrowed reader. A short body write starts a scoped writer so the reader can observe refusals. See the [native client](../../examples/client#native-rattle) and [executable](examples/client_example.rs).

[ClientConnection::download](../../examples/client#download-into-a-destination) writes decoded content into a borrowed `Write` destination. The call is synchronous. Check the final status before publishing the output. A failure can leave a prefix.

Two [connection pools](../../spec/CLIENT-POOL.md) sit on top of the client. [`ClientPool`](src/client_pool.rs) blocks the calling thread and is cheapest for a few callers. [`AsyncClientPool`](src/async_pool.rs) returns a future, and one thread serves every request. Use it when many requests wait at the same time. [`ClientConnect`](src/connect.rs) opens connections [by host name](../../spec/CLIENT-CONNECT.md).

Start with the [standalone handler](examples). The [http11 library](src/lib.rs) exposes `Server`, `ServerOptions`, `Request` and `Response`. Pass your address to `Server::bind` and your handler to `Server::serve`. If your application already accepts connections, call `serve_connection` on an accepted TCP stream.

## Serving an endpoint table

Build one [`Endpoints` table](src/endpoints.rs) for the listener. Each route
chooses which headers to keep, how to read the body and how many decoded
bytes to accept. For example, this echo handler accepts at most three bytes.

```rust
use http11::{Endpoints, Response, Server, ServerOptions};

let routes = Endpoints::new()
    .fixed_text("GET", "/health", "ok", 0, None)?
    .buffered("POST", "/echo", &[], 3, None, |request| {
        Response::new(200, request.body)
    })?;
let server = Server::bind("127.0.0.1:8080", ServerOptions::default())?;
server.serve_endpoints(&routes)?;
```

On this listener a four-byte `Content-Length` on `POST /echo` gets 413
before 100 Continue or handler dispatch. For incremental input use
`streaming` on the same table. Its callback receives a borrowed
`EndpointBody` and can read or drain the decoded bytes.

For [graceful shutdown](#stopping-the-listener-on-linux), give the
signal thread the shutdown handle and call `server.serve_endpoints(&routes)`
on the graceful server. Workers share the table and its concurrency
limits. The [handover adapter](checks/activation.rs) uses both body
modes on a listener passed between processes.

## Limiting connections from one address

Set `ServerOptions.max_connections_per_address` to a positive number to limit sockets per IPv4 address or IPv6 /64. For example, `hello 8080 2` admits two connections from one address. The default is zero (disabled). Leave it disabled behind a shared proxy unless the proxy itself is the intended unit. Only the TCP peer counts. The listener ignores forwarding headers.

Ordinary and graceful listeners, including inherited listeners, count from acceptance through teardown. Each server instance has its own counters. An excess connection gets one nonblocking attempt at a 503 response and closes without retiring another idle peer. Hosts calling `serve_connection`, `serve_transport` or their streaming counterparts handle per-address admission themselves. See the [connection policy](../../spec/CONNECTIONS.md).

## Reading a request as it arrives

```rust
use std::io::Read;
use http11::{Server, ServerOptions, Response};

let server = Server::bind("127.0.0.1:8080", ServerOptions::default())?;
server.serve_streaming(|_request, body| {
    let mut prefix = [0; 1];
    match body.read(&mut prefix) {
        Ok(0) => Response::new(204, Vec::new()),
        Ok(_) if body.drain().is_ok() => Response::new(200, prefix.to_vec()),
        _ => Response::new(400, Vec::new()),
    }
})?;
```

The handler borrows a [RequestBody](src/request_body.rs) for one call. `Request.body` and `Request.trailers` stay empty. `content_length()` returns `None` for chunks. Read into a nonempty slice until EOF or call `drain()`. Check `is_complete()` and `trailers()` before publishing the result. The reader validates framing even when discarding data. A failed read overrides the handler response.

Use `serve_connection_streaming` on an accepted socket or `ServerProtocol::serve_transport_streaming` for a custom transport. Reads are synchronous under one body deadline. Bound work and storage in the callback. This path skips the buffered body reservation. [Executable handler](checks/request_body.rs) · [When a partial read closes the connection](../../spec/REQUEST-END.md).

## Taking an upload in pieces

```rust
use http11::{Request, RequestBody, Response};

fn count(_request: Request, _body: &mut RequestBody<'_>) -> Response {
    let mut size = 0;
    Response::receive(move |piece| {
        size += piece.content.len();
        piece.trailers.map(|_| Response::new(200, size.to_string().into_bytes()))
    })
}
```

Return this from a streaming handler. The server calls the callback with what has arrived, and [a slow client does not hold a worker](../../spec/CONNECTIONS.md#what-if-a-handler-reads-its-upload-as-it-arrives) between two calls. Reading from `RequestBody` does.

- Return `None` to go on, or the reply. The last piece has `trailers` and needs a reply. `None` there gives a 500.
- **Commit nothing before the last piece.** If the upload is cut, late or malformed, the callback is dropped without it.
- A reply before the end closes the connection.
- Any worker may make the next call, so the callback must be `Send`. Do not wait for events in it.
- The final reply may use `pieces`. It cannot be another `receive` or `duplex`.

[Tests](../../tests/library/received.py).

## Sharing connection slots

To run two generations of a listener alongside a host supplying its own
transports, clone one budget into all three sets of options.

```rust
use http11::{ConnectionBudget, ServerOptions};

let slots = ConnectionBudget::new(5);
let options = || ServerOptions {
    workers: 1,
    max_connections: 2,
    connection_budget: Some(slots.clone()),
    ..ServerOptions::default()
};
```

Each listener reserves two slots at startup. A parked connection still
occupies a slot. Both listeners together leave one slot for a hosted call.
Use `slots.free()` for observation only. The default `None` leaves these
limits independent.

* A bind or inherited listener returns `WouldBlock` if the whole pool cannot
  fit. The reservation follows the listener through graceful shutdown.
  Dropping the server returns the slots even if a shutdown handle survives.
  A concurrent second `serve` on a budgeted ordinary listener also gets
  `WouldBlock`. One reservation covers one pool.
* Every `Server::serve_connection*` and `ServerProtocol::serve_transport*`
  call reserves one more slot until its transport is dropped. On refusal
  the call returns `None` before HTTP I/O. It drops a moved transport and
  leaves a borrowed socket with its owner. Other failures can also return
  `None`.

See the [running example](examples/connection_budget.rs) and
[shared checks](../../tests/server/admission/connection_budget/).
The kernel backlog and buffered request bytes have separate limits.

## Sharing a buffered request budget

Each listener or hosted `ServerProtocol` has its own 128 MiB limit by default. If two listeners and a custom host must fit under one ceiling, clone a single handle into their options.

```rust
use http11::{RequestBodyBudget, Server, ServerOptions, ServerProtocol};

let budget = RequestBodyBudget::new(128 * 1024 * 1024);
let options = || ServerOptions {
    body_budget: Some(budget.clone()),
    ..ServerOptions::default()
};
let public = Server::bind("127.0.0.1:8080", options())?;
let admin = Server::bind("127.0.0.1:8081", options())?;
let hosted = ServerProtocol::new(options())?;
```

A shared budget replaces `max_buffered_body_bytes` for request admission only. Its capacity must cover `max_body_bytes`. A server can start while another holds bytes. Use `capacity()` to size the group and `available()` for a snapshot. A snapshot cannot guarantee admission.

The [reservation rule](../../spec/CONNECTIONS.md#how-much-body-data-may-a-listener-admit) applies before 100 Continue. A fixed upload reserves its declared length, a chunked upload reserves the request limit, and a streaming handler owns its storage. A refusal sends 503. Dropping the exchange returns its bytes even on a read error, write error or interrupted shutdown. Bytes retained by application code, socket buffers and allocator overhead need separate limits.

The [shared probe](../../tests/library/body_budget.py) gives the streaming handler its own port because Rattle selects the handler before reading the request. After a native build, run these from the repository root.

```sh
python -m tests.library.body_budget "Native Rattle"
python evidence/check-rattle-body-budget.py
```

The second command builds a version that reserves from private counters. The other listener then sends 100 where the test requires 503. These are executable checks. The atomic counter, its lifetime through output and the scheduler still require separate verification.

## Shedding work under pressure

Your host samples CPU and memory. The server can use the higher reading to decide what new work to take. The default is `None`, which keeps fixed admission. The [policy](../../spec/OVERLOAD.md) explains the choices.

```rust
use http11::{AdmissionPressure, ServerOptions};

// Thousandths of the budget: low, drain, refuse. Three cool samples reopen.
let pressure = AdmissionPressure::new(600, 800, 950, 3, Duration::from_secs(2))?;
let options = ServerOptions { admission_pressure: Some(pressure.clone()), ..ServerOptions::default() };
// At the end of each sampling interval:
pressure.publish(cpu, memory);
```

The numbers are examples. We have not measured them. Clone the handle into each listener that shares the resources.

- From `drain`, an ordinary response finishes and closes its connection. A new CONNECT or Upgrade gets 503.
- From `refuse`, a new request gets 503 before any 100 Continue. Its handler does not run and its body reserves nothing.
- A request keeps the decision from its admission, even when a slow upload moves to another worker.
- Without a sample for the given age, or after `unavailable()`, the server returns to its fixed limits. Those apply in every mode.
- Invalid, oversized and unmatched requests keep their own errors.

[admission.rs](src/admission.rs) keeps the whole reading in one atomic word, so no lock is taken and no reader mixes two samples. [Lean](../../lean/Overload.lean) checks the decision in [pressure.rs](src/pressure.rs) row by row. The [host](checks/pressure.rs) for the live checks runs an ordinary listener, a graceful one and connections that it accepts itself.

## Switching protocols

[Open a tunnel or propose an Upgrade](../../examples/client#taking-ownership-in-rattle) with the public client. [ClientHandoff](src/client_handoff.rs) owns the original buffered reader. A separate writer hides the read capability of a cloned TCP handle. Otherwise, a read through that handle could overtake the buffered prefix.

The [native contract](outbound/src/lib.rt) covers the decision on a classified head. The [Lean comparison](../../spec/HANDOFF.md#can-refusing-every-upgrade-pass-verification) checks its completeness. [Scripted reads](checks/handoff.rs) exercise byte ownership and connection lifetime.

## Accepting a protocol switch

Set either option on the listener. Both default to `None`. The handler can still refuse an eligible request. This example echoes opaque bytes and opens no outbound connection. Add application authorization before accepting a real switch.

```rust
use http11::{Response, Server, ServerHandoff, ServerOptions};
use std::io;

fn echo(channel: &mut dyn ServerHandoff) -> io::Result<()> {
    let mut buffer = [0; 8192];
    loop {
        let n = channel.read(&mut buffer)?;
        if n == 0 { return Ok(()); }
        channel.write_all(&buffer[..n])?;
        channel.flush()?;
    }
}

fn main() -> io::Result<()> {
    let options = ServerOptions {
        tunnel_authority: Some("origin.test:443".to_owned()),
        upgrade_protocol: Some("chat/Ab".to_owned()),
        ..ServerOptions::default()
    };
    Server::bind("127.0.0.1:8080", options)?.serve(|request| {
        if request.method == "CONNECT" { Response::accept_tunnel(echo) }
        else if request.path() == "/chat" && request.upgrade_protocol.is_some() {
            Response::accept_upgrade(echo)
        } else { Response::new(403, Vec::new()) }
    })
}
```

CONNECT requires an exact configured target with port and a matching Host. By default only GET qualifies. The server sets `request.upgrade_protocol` only when Connection nominates Upgrade and the offer contains the configured layer. The [default profile](../../spec/HANDOFF.md#when-may-a-server-publish-the-channel) also requires another request slot, no close decision, no Expect, no transfer coding and no positive content length. The parsed decision survives changes to the application headers.

To [switch after an upload](../../spec/HANDOFF.md#when-can-native-rattle-send-101), add both fields to the options above.

```rust
upgrade_methods: vec!["GET".to_owned(), "POST".to_owned()],
allow_upgrade_with_body: true,
```

Methods match exactly. The list replaces the default and cannot include CONNECT. A buffered handler receives the complete upload. In a streaming handler, finish reading or call `input.drain()` and check its result before accepting. The last data byte of a chunked request still leaves its terminator and trailers. Accepting early closes with 500. A framing error takes precedence over acceptance. With a supported Expect and a body the server flushes 100 before the read and 101 before calling the new owner.

The server checks status and optional application headers before writing 200 or 101. A body, trailers, reserved field or ordinary successful CONNECT response produces a 500 and closure. Once the write starts, a failure ends the exchange. The [callback](src/server_handoff.rs) runs only after the head flushes. Its mutable borrow routes reads through the original buffered reader, writes directly to the transport and ends when the callback returns. No HTTP successor is dispatched. The [native lifetime check](../../evidence/check-rattle-borrow.py) compiles this example, then confirms that extending the callback borrow to `'static` fails. The blocking worker checks the shared budget at I/O and completion boundaries. It cannot interrupt arbitrary application code.

### Supplying a transport

For an application that already owns a duplex transport, create one `ServerProtocol::new(options)?` and share it across connections. Call `protocol.serve_transport(transport, handler)` for each one. It consumes the transport and shares the buffered request budget. The host manages concurrency and final teardown. The TCP listener already handles those tasks.

Implement `TimedRead`, `Write` and `ServerTransport`. Honor the latest read or write timeout. A transport can buffer output. Its `flush` must release pending bytes to the underlying connection or report failure. The server [flushes 100 Continue before reading the body](../../spec/HANDOFF.md#can-both-peers-wait-after-the-server-writes-100) and flushes each completed final response before waiting for more requests or returning. Streaming writes can stay buffered until completion.

The default `ServerTransport::flush_with_timeout` applies the remaining write timeout and calls `flush`. Direct [TCP flush](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/third_party/rust/std/src/net/tcp.rt#L233-L235) returns immediately, so its override skips an extra [socket option call](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/third_party/rust/std/src/net/socket/options.rt#L120-L122). The [test transport](checks/server_handoff.rs) observes the explicit switch flush, limits each read and records the exact position when the callback starts. The [portable server checks](../../conformance#transfer-a-server-connection) run without binding a listener.

If it is a plain TCP socket, return its descriptor from `direct`. Then the kernel can send files to it. Otherwise the server copies them.

## Client transports

`ClientConnection<T>` owns one duplex byte stream. The default type is `TcpStream`. Existing TCP applications keep using `ClientConnection::new(socket, authority, options)`. The [controlled reader](checks/window.rs) supplies its own stream so a test can choose exactly which bytes the parser sees on each refill.

A transport implements `Read`, `Write`, [TimedRead](src/phase.rs) and [ClientTransport](src/connection.rs). Use these rules when adding one.

- Return zero for orderly EOF and an error for failed input. The [same bytes can have different outcomes](../../spec/CLIENT-EOF.md#did-the-client-see-eof-or-an-error). Set the next blocking wait from the supplied read timeout. The phase checks its remaining time before and after a refill.
- Configure a write timeout. A single request head, a [batch](../../spec/CLIENT-PIPELINE.md#what-if-the-write-stops-at-byte-32) or a [switch request](../../spec/SWITCH-FAILURE.md) gets one write budget through flush. This budget covers retries and short writes. Body writes and response reads have separate timing rules. Implement `write_wait` to adjust the remaining wait or make `configure` safe to repeat. Both read and write durations must fit in u64 nanoseconds. Make writes visible without waiting for an explicit flush. A caller wrapping another buffered protocol must provide that guarantee.
- Attempt one nonblocking upload write. Report the number accepted, including zero when blocked. Return an independent writer for any unsent tail, sharing the same send direction. The library joins it before releasing the borrowed request.
- Interrupt that writer on `shutdown_write` while leaving the receive direction available. A peer can wait for that signal before sending a refusal body.

For streaming sources, the TCP writer uses `abort_upload` to wake a pending reader on source failure. Custom transports should provide an equivalent wakeup or bound their read wait. The default hook does nothing.

The test transport covers GET, HEAD, CONNECT and Upgrade. It rejects uploads. The TCP implementation uses the [duplex tests](../../conformance#uploads-with-simultaneous-responses) to exercise partial uploads, refusal and half-close.

## Forwarding a request to another server

`Proxy` sends a request to the origin of a `ClientPool` and returns the reply, with both bodies streamed. It removes what must not travel, writes its own fields last, and turns a failure into a status without detail. Set `continue_on_read`, so that the origin decides whether a client may send its body. [The rules, an example and what is missing](../../spec/PROXY.md).

`ClientPool::open` is what it is built on: it returns when the head of the reply is here, and `PendingReply::copy_to` reads the content later. The connection stays taken until then, or until you drop the reply.

## Writing a response

`Response::new(200, request.body)` transfers the request buffer directly to the response. For generated bytes, pass `Vec::with_capacity(size)` instead. The public `response.body` implements `std::io::Write`, so a serializer can write straight into it.

For plain text, `Response::text` copies a borrowed string once. Use `Response::from_string` to keep the allocation you formatted into.

```rust
use http11::Response;
use std::fmt::Write;

fn greeting(name: &str) -> Response {
    let mut text = String::with_capacity("Hello, !".len() + name.len());
    write!(text, "Hello, {name}!").unwrap();
    Response::from_string(200, text)
}
```

The buffered constructors use the complete body to determine framing. The server offers a validated head, the original body slice and any trailer suffix in one vectored write. It uses a single ordinary write when only the head remains. A transport can accept a partial vector or use the default scalar fallback. The [cursor rule](../../spec/OUTBOUND.md#when-is-the-last-slice-finished) describes how to resume without duplicating bytes.

## Sending stored content

```rust
fn reply(stored: &std::sync::Arc<Vec<u8>>) -> http11::Response {
    http11::Response::shared(200, stored.clone())
}
```

Use this for content that many clients ask for. The server sends it without a copy and keeps a reference until the client has the reply, so replacing the stored value does not change a reply on its way. Leave `body` empty: content in both places gets a closing 500. A reply waiting for a slow client counts in full toward the memory allowed for unsent replies, even when several share one value. The [example store](examples/store.rs) does this for GET. [Tests](../../tests/library/shared_replies.py).

## Streaming a response

```rust
fn reply() -> http11::Response {
    http11::Response::stream(200, Some(3), |body| {
        body.write(b"a")?;
        body.write(b"\r\n")
    })
}
```

Pass `None` for an unknown length. The [writer](src/lib.rs) borrows each slice for the duration of the call. The callback may move owned state into the response. It runs once on the connection's blocking worker, after header validation and commitment. It cannot retain the writer. HEAD skips the callback. An unknown length omits framing fields on HEAD. Use the constructors when creating a response because the producer is a private field.

Each nonempty write produces a chunk when the length is unknown or optional trailers are negotiated. The writer formats the size on the stack and offers it with the borrowed payload and CRLF in a [single vector](../../bench/rattle). A supplied length remains binding in both cases. Empty writes do nothing. If any write fails, propagate the error. A later success cannot undo that failure. The library owns the terminal chunk, trailer section and permission to process another request. See the [test handler](checks/handler.rs) and [proof boundaries](../../spec/OUTBOUND.md#can-a-failed-writer-recover).

## Replying with a file

```rust
fn page(path: &str) -> std::io::Result<http11::Response> {
    let file = std::fs::File::open(path)?;
    let size = file.metadata()?.len() as usize;
    Ok(http11::Response::file(200, file, 0, size))
}
```

On Linux the kernel sends the file without a copy, and a slow client holds no worker. Pass an `Arc<File>` to share one. Never use a path from the request without checking that it stays in your folder. See [the rules](../../spec/CONNECTIONS.md#can-a-handler-reply-with-a-file).

## Making a reply in pieces

```rust
use std::io::Read;

fn download(mut file: std::fs::File, size: usize) -> http11::Response {
    let mut left = size as u64;
    http11::Response::pieces(200, Some(size), move |piece| {
        let count = file.by_ref().take(65536.min(left)).read_to_end(piece)?;
        left -= count as u64;
        Ok(left > 0)
    })
}
```

Use this for a large reply. The server asks for the next piece once the previous one has been written. If a write stalls, the listener can [set the piece aside](../../spec/CONNECTIONS.md#what-if-a-handler-makes-its-reply-as-it-goes) and serve another client when the piece fits its pending response allowance. A `stream` callback keeps its worker.

- Add content to the empty buffer. Return true if there is more and false for the last piece.
- Every piece but the last needs content. Pass `None` for an unknown length.
- An error in the first piece gives a 500. A later one closes the connection.
- All pieces share one `write_timeout`. HEAD does not ask for any.
- Any worker may make the next call, so the callback must be `Send`. Do not wait for events in it.

[Tests](../../tests/library/pieces.py).

### Sizing pending responses

A service accepting small uploads can serve large downloads without raising its upload limit.

```rust
let options = http11::ServerOptions {
    max_body_bytes: 4096,
    max_buffered_body_bytes: 32768,
    max_pending_response_bytes: Some(1024 * 1024),
    ..http11::ServerOptions::default()
};
```

Allow for the entire framed reply or current piece, including any prefix already written. A [64 KiB chunk needs 65,545 bytes](../../bench/rattle/writer_reuse/#how-much-room-does-a-piece-need) between the first and last chunks. Include the head on the first piece and any closing framing and trailers on the last.

An oversized write keeps its worker. When several waiting replies together exceed the target, the listener can close waiting connections. This setting controls which writes may wait without a worker. Active writes, application allocations and socket memory can exceed it. It applies to ordinary and graceful listeners. A host driving a socket directly owns its scheduling.

## Sending Early Hints

```rust
fn page() -> http11::Response {
    http11::Response::early_hints("</style.css>; rel=preload; as=style", || {
        http11::Response::early_hints("</app.js>; rel=preload; as=script", || {
            http11::Response::text(200, "hello")
        })
    })
}
```

`Response::early_hints` takes one Link value and the next step. The server writes a `103 Early Hints` with that field, flushes it and then calls the step on the same worker. The step returns another hint or the final response. To put more Link fields in one 103, push them onto `headers` of the value that `early_hints` returned.

- An HTTP/1.0 client gets no 103. The steps still run and it receives the final response alone. A dropped hint is not checked, but it still counts toward `max_interim`.
- A hint carries only Link fields. Any other field name, a value that is empty or has a control byte, a body, trailers, more than 100 fields, a line over 8,192 bytes or a section over 65,536 bytes gets a closing 500. No part of that hint is sent.
- `ServerOptions.max_interim` (1 to 16, default 16) limits the 1xx responses for one request. A 100 Continue counts as one. One hint too many gets a closing 500.
- One `write_timeout` covers the first hint, every step and the final response. If a hint write or flush fails, or time runs out, the server sends nothing more on that connection.
- Hints cannot be used with CONNECT or be followed by a protocol switch. A streaming handler must finish reading the request before it returns the first hint.

The final response is framed as it would be without hints, and the connection stays reusable. Use hints only where the client and every proxy in between handle 103. [Rules, example exchange and checks](../../spec/EARLY-HINTS.md#what-did-the-rattle-checks-add).

## Replying during an upload

```rust
use std::io::Read;

fn acknowledge(request: http11::Request, _body: &mut http11::RequestBody<'_>) -> http11::Response {
    if request.method != "POST" { return http11::Response::new(405, Vec::new()); }
    http11::Response::duplex(200, |duplex| {
        let mut block = [0u8; 8192];
        loop {
            let count = duplex.read(&mut block)?;
            if count == 0 { return Ok(()); }
            duplex.write(&block[..count])?;
        }
    })
}
```

Return `Response::duplex` straight from a streaming handler (`serve_streaming` and its relatives). The server checks the head, writes and flushes it, then calls the producer on the same worker with a [`Duplex`](src/lib.rs). `read` and `drain` go on from where the handler stopped reading, with the same length and body limit. `write` sends one chunk and flushes it before it returns, so a client that waits for an acknowledgement before sending more is not left waiting. An empty write sends nothing.

- Read or drain to the end of the request. Only then, and only if the producer returns `Ok`, does the server send the last chunk and any trailers. Otherwise the reply stays incomplete and the connection closes. The server never starts a second status line after the head.
- After a failed read every later `write` fails, even if the producer ignores the error. A truncated or malformed upload cannot be followed by more output.
- The reply is always chunked. An HTTP/1.0 client gets the bytes without chunk framing and the close ends them, so it cannot tell a reply that was cut short from a whole one.
- A HEAD or CONNECT request, a 204, 205 or 304 status, a buffered handler and the step after an Early Hint cannot have a duplex reply. Each gets a closing 500 before any part of the duplex head.
- `Expect: 100-continue` is answered before the handler runs, as for any streaming request.
- The upload keeps the `body_timeout` that started after any 100 Continue, with the time it earned before the transfer. It earns no more after that. Output must also finish within one `write_timeout` that starts at the transfer. Whichever ends first stops both directions, the last chunk and the last flush. If the body deadline has already passed when the handler returns, the connection closes without a reply.
- A complete exchange leaves the connection reusable unless the request or the listener asked to close.
- During a graceful stop the exchange may finish within the grace period. When the period ends the server cuts it off.

### Sending a large reply during an upload

The echo above alternates on one thread. If the client uploads before reading the rest of a large response, both socket windows can fill. On TCP, use [`parallel`](src/duplex.rs) when the two directions can make progress independently.

```rust
use http11::Response;

fn send_while_receiving(reply: Vec<u8>) -> Response {
    Response::duplex(200, move |exchange| {
        exchange.parallel(
            |input| {
                let mut block = [0u8; 8192];
                while input.read(&mut block)? != 0 {
                    // Process independent upload records here.
                }
                Ok(())
            },
            |write| write(&reply),
        )
    })
}
```

The connection worker reads the rest of the upload, including any trailers. A scoped thread writes borrowed response slices. Both callbacks must succeed and the reader must reach the end. A failure interrupts the socket and stays recorded even if the producer catches it. After a successful join the producer can inspect trailers and write more segments. Neither direction gets a new deadline.

Each participating connection adds at most one live writer and one duplicate TCP descriptor. Ordinary duplex calls add neither. Custom transports default to `Unsupported`. Only implement `ServerTransport::parallel_writer` for a direct TCP stream with no intermediate buffers. Application callbacks must return on failure. Socket shutdown cannot stop independent computation.

[Rules and checks](../../spec/DUPLEX-RESPONSE.md#what-does-rattle-guarantee) · [Test host](checks/duplex_progress.rs)

## Bounding response writes

One `write_timeout` covers a final response, starting when the server begins to write the head. Buffered and streaming responses share this rule. Short writes, interrupted calls, the body producer, trailers and the final flush spend the remaining time. The server checks elapsed time again after each successful write or flush. If the last byte returns late, the client may have received it, but the server closes without dispatching a pipelined successor. A separate budget covers 100 Continue before body reads. A successful CONNECT or Upgrade uses `handoff_timeout` for the switching head, flush and callback.

The [native clock contract](clock/src/lib.rt) proves the remaining-time calculation. The [transport checks](checks/server_handoff.rs) exercise how the server uses it. Run `bazel-bin/handler_checks --server-write-budget` after building the checks. A blocked socket still occupies a worker, and the clock cannot preempt an application callback.

## Connection ownership

The library and the protocol fixture share [worker startup and phase readers](src/phase.rs) and the [connection session](src/lib.rs). The [library listener](src/room.rs) manages idle connections separately. Each worker owns one socket, reuses the request-line buffer and finishes one request before dispatching the next. Other workers can call the same handler concurrently. Both listeners start accepting only after all worker launches succeed. In the library, the caller is not a worker. It closes connections that have been quiet for too long and, in graceful mode, watches the shutdown. Launch failure unlocks the gate with readiness false and joins every earlier child before returning the launch error. The startup lock stays off the request path. [Startup evidence](../../spec/SHUTDOWN.md#when-is-a-listener-ready) distinguishes worker completion from Linux task retirement. The `worker_startup_is_atomic` test in [phase.rs](src/phase.rs) injects a launch error in the compatibility build. From the repository root, `python evidence/check-rattle-startup.py` also checks that the test fails if readiness starts true. On the public listener, a connection that sends nothing gives its worker back within 100 ms and [waits without one](../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection), and so does one that sends [part of a request](../../spec/CONNECTIONS.md#what-if-the-request-itself-is-slow) or [reads its reply slowly](../../spec/CONNECTIONS.md#what-if-the-client-reads-slowly). At `max_connections` one worker holds one new client and the rest wait in the kernel queue. The caller closes the connection that has waited longest for its next request, once that is 100 ms or more, and the client takes its place. A request that has begun keeps its connection. A graceful listener uses a second descriptor per connection so a stop can end a blocked read. See [a full listener](../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot). [Independent progress tests](../../spec/CONNECTIONS.md) exercise that boundary.

| Library option | Default | Scope |
| --- | ---: | --- |
| `workers` | 8 | Requests served at the same time. A [pending write](#sizing-pending-responses) can release the worker once the handler returns. A streaming callback runs on its worker until it returns |
| `max_connections` | 512 | Open connections, including quiet ones. At least `workers` |
| `accept_retry_delay` | 100 ms | Pause after accept failure. Interrupted calls retry immediately |
| `header_timeout` | 10 s | Start line and all headers, including refills |
| `body_timeout` | 30 s | Entire request body, including chunk framing and trailers, plus [one second for every 64 KiB of content received](../../spec/TEARDOWN.md#how-long-may-an-upload-take) |
| `write_timeout` | 30 s | One response across all writes, the streaming producer and flush |
| `handoff_timeout` | 5 s | Switching head, flush and protocol callback together |
| `drain_timeout` | 100 ms | How long to read late input after [output shutdown](../../spec/TEARDOWN.md) |
| `max_requests` | 1,000 | Request count per connection |
| `max_body_bytes` | 16 MiB | Decoded request body per exchange |
| `max_buffered_body_bytes` | 128 MiB | [Shared reservations](../../spec/CONNECTIONS.md#how-much-body-data-may-a-listener-admit) for all requests on this Server, including full per-request charges for chunks unless a shared request budget replaces this limit |
| `max_pending_response_bytes` | `None` | [Pending replies per listener](#sizing-pending-responses). Defaults to `max_buffered_body_bytes` even with a shared request budget. `Some(0)` keeps writes on workers |

Use `..ServerOptions::default()` for unspecified fields. Existing exhaustive literals need `max_pending_response_bytes: None` to retain the old behavior. The synchronous handler has no deadline. The listener validates Upgrade syntax even when switching is disabled.

Add optional response metadata to `Response.trailers` in order. The writer validates it before sending the head and selects chunked framing only for eligible requests. See the [handler example](../../examples#optional-response-trailers) and [delivery rules](../../spec/RESPONSE-TRAILERS.md#when-does-a-handler-send-trailers).

## Counting how exchanges end

Share one `ServerMetrics` across listeners, or implement `ExchangeObserver`
to send exchange and listener outcomes to an existing metrics system.

```rust
use http11::{ExchangeObserver, ExchangeOutcome, ListenerOutcome, Server, ServerMetrics, ServerOptions};
use std::sync::Arc;

let metrics = Arc::new(ServerMetrics::new());
let observer: Arc<dyn ExchangeObserver> = metrics.clone();
let options = ServerOptions { observer: Some(observer), ..ServerOptions::default() };
let server = Server::bind("127.0.0.1:8080", options)?;
// Serve with the handler of your choice. After workers join:
let completed = metrics.count(ExchangeOutcome::Completed);
let overloaded = metrics.count(ExchangeOutcome::Overloaded);
let expired = metrics.listener_count(ListenerOutcome::TimedOut);
let failed = metrics.listener_count(ListenerOutcome::Failed);
```

The listener and custom transport paths use the same [exchange loop](src/lib.rs).
Waiting for the first byte produces no event. A partial second request after a
successful first one can produce its own event. A 100 Continue and the final
response belong to one exchange. A switch includes the borrowed channel callback.

| Outcome | What it tells you |
|---|---|
| `Completed` | The handler's response finished, including a deliberate 503, or the protocol callback completed. |
| `Rejected` | The server refused the request. A truncated message counts here. |
| `Overloaded` | The server could not reserve buffered body capacity before dispatch. |
| `ApplicationFailed` | The response was invalid, the producer broke its length promise or an application callback returned an error. |
| `TransportFailed` | The transport failed, including a host timeout before the server deadline. A callback cannot hide a failed channel operation by returning success. |
| `Cancelled` | Shutdown prevented admission or the host interrupted the exchange at grace expiry. |
| `HeaderTimeout`, `BodyTimeout`, `ResponseTimeout`, `HandoffTimeout` | The server exhausted the corresponding phase budget. There is no separate handler timer. |

A failed error write preserves the reason for refusal. Forced cancellation
takes precedence over any outcome still pending when the worker reports.
During grace a handler can finish an ordinary response. If the worker
observes stop while deciding a switch, a valid switch counts as `Cancelled`
and an invalid one counts as `ApplicationFailed`. Both receive a 500 and
neither invokes the new owner. See the [paired tests](../../tests/library/README.md#how-did-each-exchange-end).

Completion describes local work. It cannot establish that the peer read the
response. The [exchange callback](src/outcomes.rs) runs on the worker.
Return promptly and do not panic. Counts are independent
relaxed atomics, so a snapshot across all buckets is consistent only after
the workers finish. With the default `observer: None` there is no event
callback or shared counter update.

### Did the listener finish?

A failed handler can still be followed by a clean drain. The separate
`listener_ended` callback runs on the calling thread. It defaults to
doing nothing. A custom observer can call `ServerMetrics::record_listener`
to retain the counts.

- `Drained` and `TimedOut` match the [graceful result](src/shutdown.rs).
  The server joins its workers and drops its listener before reporting.
- `Failed` means a bind, graceful setup, listener adoption or serving call
  returned an error. A successful setup has no outcome yet. The ordinary
  serving loop has no stop signal and reports only a failure to start.
  It borrows the bound server, so its caller still owns that socket.
- Serving one socket or custom transport produces exchange reports only.
  Dropping an unused server and process termination produce no report.

The [outcome adapter](checks/outcomes.rs) checks one listener result
after each stop or bind conflict independently of all request counts.
See [the shutdown rules](../../spec/SHUTDOWN.md).

## Stopping the listener on Linux

Choose a nonzero grace duration at startup. Give the control handle to your signal or management thread before calling `serve`.

```rust
let server = Server::bind(address, options)?.graceful(grace)?;
let stop = server.shutdown_handle();
std::thread::scope(|scope| {
    scope.spawn(move || {
        wait_for_stop_signal();
        stop.stop().expect("stop listener");
    });
    server.serve(handler)
})
```

Supply the signal source and handler. The result distinguishes `Drained` from `TimedOut`. Repeated stop calls share one deadline. Blocking application code must cooperate with cancellation, for example through a cloned handle's `is_cancelled()` or `wait_cancelled()`. Budget one additional descriptor for the listener and one for every occupied slot. See the [runnable adapter](checks/shutdown.rs) and [shutdown rules](../../spec/SHUTDOWN.md).

### Serving a socket opened by a supervisor

On Linux x86-64, let the host bind and listen once. Set nonblocking mode **before** cloning the listener. Keep the original alive while the server drains. Give each generation one dedicated duplicate.

```rust
use http11::{GracefulServer, ServerOptions};
use std::net::TcpListener;
use std::time::Duration;

let host = TcpListener::bind(address)?;
host.set_nonblocking(true)?;
let server = GracefulServer::from_listener(
    host.try_clone()?, ServerOptions::default(), Duration::from_secs(5),
)?;
let stop = server.shutdown_handle();
let outcome = std::thread::scope(|scope| {
    scope.spawn(move || {
        wait_for_stop_signal();
        stop.stop().expect("stop accepting");
    });
    server.serve(handler)
})?;
```

Use the signal thread shown above, or follow the [process adapter](checks/activation.rs). The methods `serve`, `serve_streaming` and `serve_endpoints` share the startup barrier and stop gate. The constructor validates the options and rejects a blocking handle. The caller must supply a listening TCP socket and keep it nonblocking. The kernel shares status flags across duplicates. The adapter assumes the supervisor passed a valid descriptor with unique ownership in the child.

To let established peers finish a head while a replacement starts, construct
the server with a second interval. Use the same serving loop as above.

```rust
let server = GracefulServer::with_preparation(
    host.try_clone()?, options, grace, preparation,
)?;
let stop = server.shutdown_handle();
// In the supervisor thread when switching generations
if stop.prepare()? {
    allow_replacement_to_accept();
}
```

The call returns true when this generation has given up the queue.
It can still be publishing sockets it accepted earlier. The window can
end immediately if empty. Use `stop.stop()?` to cut it short or
`stop.wait_stopping()` to observe actual shutdown. Repeating preparation
does not restart its clock. With no window configured, preparation requests
ordinary stop and returns false. [See both original sockets in the tests](../../tests/server/shutdown/handover/rattle/).

Free workers wait for an event outside the admission lock. An accept checks stop again under it. Stop wakes them all, so there is no polling interval to wait for. The server joins every worker. An empty acceptor has no connection to drain. The grace interval covers occupied slots, including teardown, and does not limit total join latency.

After stop, a replacement can accept the clients still in the kernel queue. The old process retains responsibility for sockets it already accepted. A successful handshake alone says nothing about whether a reply will arrive. See the [handover schedule and proof boundaries](../../spec/ACTIVATION.md).

## Checking connection reuse

A handler can answer three identical GETs correctly while retaining the
first target or Host. The [reuse handler](checks/reuse_marks.rs) echoes
`Request.target` and `Request.authority` so the [shared driver](../../tests/framing/reuse/)
can compare each reply with its request. The four schedules repeat the
same GET, vary the target, vary Host or send the first two GETs together.

Run from the repository root with the [native tools](../../docs/guide.md#toolchains).
The [recorder](checks/reuse_marks.py) compares the executable with its
native verdict before starting the listener. The C#, Blood and C17 runs
and their three controls still use the shared driver directly.

```sh
source env.sh
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :reuse_marks)
(cd vigil && blood build -o bin/vigil)
python3 -m src.rattle.checks.reuse_marks ../scratch/reuse_rattle.trace
vigil/bin/vigil judge vigil/models/reuse.vigil ../scratch/reuse_rattle.trace --unit ns
```

All 12 replies in the [recorded run](../../spec/vigil/traces/reuse_rattle.trace)
matched in order. The run used 707e3206 on Linux 6.18.44 x86-64, built here with
the native Bazel graph and its local cache.
The verdict and executable both had SHA-256
`acb29e9ba4f3c3b5516bd65c0eab39eedd19201b07ab13d04965416d9f0af24e`.

This connects [reuse.vigil](../../vigil/models/reuse.vigil) to one run
of each schedule. The driver records its writes and the replies, so it cannot tell whether
two GETs sent together arrived in one read. The verdict gives no proof
of socket behavior across arbitrary schedules.

## Protocol fixture

The [native build](BUILD.bazel) compiles Rattle’s Rust dialect with the `contracts` feature. The `.rs` files contain the socket and protocol implementation. The `.rt` files define the verified components. A separate rustc compatibility build skips native verification.

- [main.rs](src/main.rs) selects a client command or starts the [fixture server](src/fixture_server.rs) on `127.0.0.1:18092`. The calling thread and seven additional workers each accept and serve one socket at a time.
- [fixture.rs](src/fixture.rs) selects the resource, evaluates preconditions and ranges, and chooses a response plan before the server sends 100 Continue. A final refusal at this point closes the connection because the request body remains unread.
- [fixture_server.rs](src/fixture_server.rs) supplies a head callback to the [shared session](src/lib.rs). Ordinary echo and health use its body collector and response writer. The callback handles special wire formats and switches. The fixture keeps a blocking worker for the connection. Public applications use the [connection scheduler](src/room.rs).
- The native fixture compiles the library source as a module. Its [poll proof](fixture/proofs/Lib.antt) names that module under `wire`. The [library proof](proofs/Lib.antt) names it under `http11`. The verdicts are separate.
- [message.rs](src/message.rs) parses message heads and bodies. [client.rs](src/client.rs) handles requests, uploads and pipelined responses.
- [handoff.rs](src/handoff.rs) handles CONNECT and Upgrade.

The nine native components cover [read budgets](clock/src/lib.rt), [line endings](lines/src/lib.rt), [Upgrade counts and selections](upgrade/src/lib.rt), [transfer codings](chain/src/lib.rt), [framing](framing/src/lib.rt), [upload permission](grant/src/lib.rt), [205 content](reset/src/lib.rt), [buffered response writing](outbound/src/lib.rt) and [trailer name appends](declaration/src/lib.rt). The outbound component checks the [client reuse decision](../../spec/CLIENT-EOF.md), [body plan](../../spec/OUTBOUND.md), [space reserved for generated fields](../../spec/SECTIONS.md#how-many-fields-can-a-handler-return), [serialized line widths](../../spec/RESPONSE-FIELDS.md), [trailer selection](../../spec/RESPONSE-TRAILERS.md#what-did-we-prove-about-sending) and [shutdown actions](../../spec/SHUTDOWN.md#what-did-the-native-proof-miss). Their proofs cover individual decisions. See the [build instructions and proof limits](../../evidence/NATIVE.md).

From the repository root in the provisioned workspace, run `./demo.sh --build` and then `./demo.sh serve rattle`.
