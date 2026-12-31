# HTTP/1.1 in Blood

For the [application, fixture and benchmark paths](../#which-server-am-i-looking-at),
start with the handler in [Hello](../../examples/blood/main.blood).
The [fixture](fixture.blood) supplies its own routes. The
[decoder](server.blood) lends each decoded slice to its destination.
A public handler can consume the message, the fixture can echo it,
and the [download command](exchange.blood) can write it to stdout.
These destinations share framing and trailer checks. Only the command
needs standard output to download a body.

The [client API](connection.blood) accepts an owned descriptor and accepts a single `ClientRequest` or a [bounded pipeline](../../examples/client#pipeline-a-batch). Use [upload](../../examples/client#stream-a-request-in-blood) to [stream the request](client_upload.blood) from a callback. It requires a Tasks provider to read responses during blocked uploads. See the [client application](../../examples/client#blood) for effects, cleanup and response ownership.

[ClientConnection.download](../../examples/client#download-into-a-destination) borrows each decoded slice for a synchronous callback. Return false to stop. Check the final status before publishing the output. A failure can leave a prefix.

Set [`ClientRequest.forward_authority`](../../examples/client#sending-a-request-through-a-forward-proxy) to the origin authority for one cleartext HTTP request through a forward proxy.

Use [`open_tunnel_to`](../../examples/client#choosing-a-tunnel-destination) to choose a CONNECT destination separately from the connection's default authority. A closing success response is refused by default.

Use [open_tunnel or upgrade](../../examples/client#taking-ownership-in-blood) for a protocol change. The [new owner](client_handoff.blood) takes the descriptor and the unread suffix together. Only local validation failure returns the original client. Match `.Refused(cleanup)` to inspect an optional close error. A successful reply [must arrive before the deadline](../../spec/SWITCH-FAILURE.md). The [decision](handoff.blood) is shared with the direct fixture. [Lean checks the extracted thresholds](../../spec/HANDOFF.md#what-did-841-handoff-tests-miss) against the same rule used for Rattle.

Use [ClientConnection.handshake](../../examples/client#adding-fields-to-a-handshake) to add your own fields to a CONNECT or Upgrade, such as a WebSocket key or a proxy login, and to read the reply if the peer refuses.

To exercise the client without a socket, supply the `std.sys.Net` effect inside `provide`. The [controlled reader](../../tests/library/blood/window.blood) uses a virtual descriptor confined to that layer. It appends at most one scripted block per `recv_upto` and counts bytes written. A read can return zero or fail with an I/O error. The [publication test](../../spec/CLIENT-EOF.md#did-the-client-see-eof-or-an-error) checks that distinction through `ClientConnection.send`. It does not exercise the host poller.

The [handler API](application.blood) defines `Request`, `Response` and `Handler`. The [listener](listener.blood) exports `ServerOptions` and `listen`. Start with the [example application](../../examples/blood).

Eight scoped workers share a loopback listener by default. Each serves one request at a time. `connections` limits how many stay open, 512 by default and 16,384 at most. [A quiet one needs no worker](../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection). When every place is taken and a client is waiting, the listener [closes the connections that have been idle longest](../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot). `max_body_bytes` limits each request to 16 MiB by default. `max_buffered_body_bytes` sets a [shared reservation limit](../../spec/CONNECTIONS.md#how-much-body-data-may-a-listener-admit) of 128 MiB by default. A buffered chunked upload reserves the per-request limit. Header, body and write deadlines apply to I/O. Handler execution has no deadline. `drain_timeout_ms` bounds [the wait for late bytes](../../spec/TEARDOWN.md#why-is-there-no-byte-limit) after shutdown and `accept_retry_ms` controls the delay after an accept error. See [limits.blood](limits.blood) for the profile ceilings.

The parser uses a [request policy](request.blood) selected at compile time. Public handlers receive the validated target and ordered fields. The [loopback fixture](fixture.blood) supplies its own resource table, conditional headers and CONNECT destination policy. Its four workers use the same bind, accept, retry and drain code. The public listener uses scoped forks because Blood’s `run_workers` groups indices above 64 onto sequential runs. A worker waiting for a connection may never return to serve the next index. A request for `/health` has no special meaning to a library handler.

Implement `wire.Handler` on a shareable type and provide `std.tasks.PoolTasks` at the entry point. This replaces the earlier callback API, which accepted closures capturing mutable state. The [stateful example](../../comparison/boundary/blood/main.blood) protects the map with a mutex during handler execution. The lock is released before response I/O. [How we check independent progress](../../spec/CONNECTIONS.md).

Add optional response metadata to `Response.trailers` in order. The writer validates it before sending the head and selects chunked framing only for eligible requests. See the [handler example](../../examples#optional-response-trailers) and [delivery rules](../../spec/RESPONSE-TRAILERS.md#when-does-a-handler-send-trailers).

Buffered handlers build the full body in `Response.body`. The [writer](application.blood) appends the body and any negotiated trailers to the encoded head when they fit in the spare capacity. Otherwise it passes the head and the handler's body to `Net.send_vectored2`. A chunked head includes the first chunk size. The writer sends the staged final chunk and trailers only after all body bytes have been accepted. This keeps the reusable connection buffer from growing with the content.

## Sending stored content

A handler that keeps content for many clients can return it from `handle_shared` as a `std.sync.Shared<std.bytes.Bytes>`, with the status and headers in `res`. The server sends it without a copy and releases its reference afterwards. Return `.None` for any other reply. Content in both places gets a closing 500. If the client reads too slowly, the server takes one copy, and a later change in the handler's store cannot reach that reply. The [stateful example](../../comparison/boundary/blood/main.blood) does this for GET. [Tests](../../tests/library/shared_replies.py).

One `write_timeout_ms` deadline covers short writes, the final chunk and the host flush for a response. A host callback must cooperate with cancellation. If the last write or flush returns at or after the deadline, the server closes without dispatching a buffered successor. Bytes already sent can still reach the peer. Run `tests/library/blood/checks --response-writes` after building the [test application](../../tests/library/blood/response_writes.blood) to exercise short writes across chunk boundaries, interrupted output and both deadline checks with a virtual clock.

## Resetting an abandoned reply

When a client stops reading, the server gives up at the write deadline. An
ordinary close would then leave the rest of the reply in the kernel, often
megabytes, for minutes after the slot returned. A reset drops it at once.
Only a host may call C, so every listener asks its host for the reset.

```blood
priv layer LinuxAbort: wire.ReplyAbort needs { std.os.Libc } {
    fn disconnect(peer: std.os.BorrowedFd, address: std.os.SockAddrIn) -> bool {
        (try std.os.Libc.connect(peer.raw_fd(), address, 16u32)) is .Ok(_)
    }
}
```

1. Copy this layer into your host.
2. Add `ffi: Ffi {}` to the host's manifest. The library needs no new permission.
3. Provide `std.os.Libc, LinuxAbort` beside `std.tasks.PoolTasks` in `main`.

The [live example](../../examples/live/blood/main.blood) does this. A host
that cannot reset provides `wire.OrdinaryClose` instead. One that provides
neither does not compile. Outside Linux every close is ordinary.

The worker calls the layer when a deadline, forced stop or eviction cuts a
reply, after it has joined any concurrent writer. The host borrows the
socket for that one call and the listener still closes it. A reply that the
kernel has taken in full is [never reset](../../spec/TEARDOWN.md#what-if-we-give-up-on-a-reply).
Virtual sockets and failed disconnects also keep the ordinary close.

## Sharing a pressure reading

The [overload policy](../../spec/OVERLOAD.md) is off by default. A host
can opt in by giving its shared byte budget one [publisher](pressure_publisher.blood).
Here are the [listener test](../../tests/server/overload/live/blood/main.blood)
settings, with a three-second lifetime. Use the budget's `listen`,
`listen_gracefully` or `protocol` method on every server in that domain.

```blood
let .Some(pressure) = wire.AdmissionPressure.new(600, 800, 950, 3, 3000) else { return 2 }
let budget = wire.RequestBodyBudget.with_pressure(134217728, move pressure)

// From one sampling task, once per fresh interval.
budget.pressure.publish(520, 810)
```

The readings are thousandths of the CPU and memory budgets. Here memory
puts the next ordinary request in Drain. The response announces a close.
If either counter fails, call `budget.pressure.unavailable()`. The fixed
byte and endpoint limits always apply. The host supplies the clock through
`std.sys.Clock` and owns collection and normalization.

## Address limits

`ServerOptions.max_connections_per_address` defaults to zero. With a nonzero cap, one [listener](shutdown.blood) counts accepted connections from each IPv4 address or IPv6 /64. IPv4-mapped IPv6 shares the IPv4 count. The listener holds the reservation through keep-alive, protocol handoff and drain, then releases it on close. Excess clients get one nonblocking attempt to send 503 and an immediate close. The peer may see only the close. With the limit enabled, the [listener](shutdown.blood) allocates one address entry per connection slot. A quiet connection still owns its entry when its worker moves on. [Admission](address.blood) scans at most `connections` entries under a lock, 512 by default. Disabling the limit skips the lookup and scan.

For a limit, supply [`wire.PeerAddress`](address.blood) and use `RequestBodyBudget.listen_with_addresses` or `listen_with_addresses_gracefully`. Pass `.None` to bind or `.Some(move fd)` to adopt a dedicated descriptor. The existing listener entry points reject a nonzero limit with `EINVAL` before serving. A host using `ServerProtocol.serve_connection` owns admission itself.

The [POSIX example](../../examples/blood#limit-simultaneous-connections-per-address) provides the trusted lookup. The provider must read the actual peer address without retaining, closing or modifying the descriptor. A failed lookup refuses that connection. A proxy's address is shared by its clients. A forwarded header never overrides the socket identity.

## Sending Early Hints

Use [`Response.early_hints`](early_hints.blood) when a page can name a resource before the final representation is ready. A call adds one Link field. Two calls on the same response add two fields to one 103. To send a second section later, call it on the fresh response in `after_hints`.

```blood
@derive(Copy)
struct Page {}

impl wire.Handler for Page {
    fn handle(_app: Page, _req: wire.Request, mut res: wire.Response) {
        res.early_hints("</style.css>; rel=preload; as=style")
    }

    fn after_hints(_app: Page, _req: wire.Request, sent: u64, mut res: wire.Response) -> bool {
        if sent == 1 { res.early_hints("</app.js>; rel=preload; as=script") }
        else { res.body.push_str("hello") }
        true
    }
}
```

For HTTP/1.1 the callback runs after a complete flush. For an HTTP/1.0 request the server skips the 103 and runs the callback to obtain the final reply. `sent` counts proposals starting at one for each request, including suppressed hints. A prior 100 Continue counts toward `ServerOptions.max_interim` (1 through 16, default 16) but never advances `sent`. The original handler owns any streaming request reader. The callback receives the same request and can select a buffered or streaming final response. Hints cannot be used with CONNECT or a protocol switch.

The worker waits for socket readiness. Callback work is cooperative. One `write_timeout_ms` budget covers the first hint through the last flush. A false return requests a closing 500 if time remains. An uncertain write stops output. Use only with clients and intermediaries that handle 103. [Rules, example exchange and checks](../../spec/EARLY-HINTS.md).

## Reading a request as it arrives

Choose streaming in `wire.Handler.stream_request` using the validated head, before admission and 100 Continue. Keep `handle` for ordinary buffered requests. In `handle_stream` the body and trailer vectors on `req` are empty. A known length may be zero. Chunked requests supply `.None`.

```blood
fn stream_request(_app: App, _req: wire.Request) -> bool { true }

fn handle_stream(_app: App, _req: wire.Request, mut res: wire.Response, _length: Option<u64>,
    read: (mut std.bytes.Bytes, wire.BodyRead) -> wire.BodyStep) {
    let prefix = std.bytes.Bytes.new()
    match read(mut prefix, .Read(1)) {
        .Failed => return,
        .End(_) => { res.status = 204; return },
        .Data(_) => {},
    }
    if read(mut prefix, .Drain) is .End(_) {
        res.body = move prefix
    }
}
```

The [callback](request_body.blood) appends to the destination. Supply a positive limit and clear or consume the buffer between reads to bound application memory. Drain skips bytes and validates framing. The first `.End(fields)` transfers any trailers. A failed read remains failed. [See the executable handler](../../tests/library/blood/request_body.blood).

The server checks the body deadline and cancellation before a read, again after it succeeds, and after this callback returns. A read that finishes too late fails without publishing its bytes or trailers, and a buffered handler does not run. [How this is checked](../../tests/library/README.md#late-body-reads-in-blood). Every 64 KiB of content received [moves the body deadline one second](../../spec/TEARDOWN.md#how-long-may-an-upload-take). Application work must cooperate. The library reserves no buffered body capacity on this path. [Why returning early closes the connection](../../spec/REQUEST-END.md).

## Streaming a response

```blood
@derive(Copy)
struct App {}

impl wire.Handler for App {
    fn handle(_app: App, _req: wire.Request, mut res: wire.Response) {
        res.stream = .Some(wire.Stream { length: .Some(3) })
    }

    fn produce(_app: App, _req: wire.Request, write: [u8] -> bool) -> bool {
        write(b"a") && write(b"\r\n")
    }
}
```

For an unknown length use `wire.Stream {}`. Leave `res.body` empty. The server validates the head and trailers before calling the producer and skips it on HEAD. A known length remains binding if negotiated trailers select chunked framing. Each nonempty write produces one chunk in that mode. An empty write cannot finish the message.

The [writer](response_stream.blood) borrows the bytes until the call returns. It uses a nonblocking descriptor and waits on poll for capacity. All writes share one deadline. The callback is sequential, and the deadline cannot interrupt computation inside the handler. Return false on failure. Ignoring a failed write still suppresses the last chunk and prevents reuse. The default producer returns false. See the [test application](../../tests/library/blood/main.blood) and [completion proof](../../spec/OUTBOUND.md#can-a-failed-writer-recover).

## Replying with a file

```blood
struct Page { path: str }

impl wire.Handler for Page {
    fn handle(app: Page, _req: wire.Request, mut res: wire.Response) {
        res.file = .Some(wire.FileReply { path: app.path.clone() })
    }
}
```

Handlers are pure, so the server opens the path. That is why listening needs `std.sys.Fs`. Add `offset` and `length` to send a part. A missing file gives a 404. On Linux the kernel sends the file without a copy, except that up to 8 KiB goes out in one write with the head. A slow client holds no worker. Never use a path from the request without checking that it stays in your folder. See [the rules](../../spec/CONNECTIONS.md#can-a-handler-reply-with-a-file).

## Making a reply in pieces

```blood
@derive(Copy)
struct Count {}

impl wire.Handler for Count {
    fn handle(_app: Count, _req: wire.Request, mut res: wire.Response) {
        res.pieces = .Some(wire.Pieces {})
    }

    fn next_piece(_app: Count, _req: wire.Request, made: u64, mut _state: std.bytes.Bytes, mut piece: std.bytes.Bytes) -> wire.Piece {
        piece.resize(65536, 120)
        if made < 1048576 { .More } else { .Last }
    }
}
```

Use this for a large reply. A listener can [set aside a stalled piece](../../spec/CONNECTIONS.md#what-if-a-handler-makes-its-reply-as-it-goes) when it fits the pending response allowance. A `res.stream` callback keeps its worker.

- Add content to the empty `piece`. `made` is how much came before it. Keep anything else in `state`, which starts with what you put in `wire.Pieces`.
- Every piece but the last needs content. Set `length` in `wire.Pieces` if you know it.
- `.Failed` in the first piece gives a 500. A later one closes the connection.
- All pieces share one `write_timeout_ms`. HEAD does not ask for any.
- Any worker may make the next call. The request no longer has its body. Do not wait for events.

[Tests](../../tests/library/pieces.py).

### Sizing pending responses

Set `max_pending_response_bytes` when a listener needs to serve large downloads while accepting small uploads.

```blood
let options = wire.ServerOptions {
    max_body_bytes: 4096, max_buffered_body_bytes: 32768,
    max_pending_response_bytes: .Some(1048576),
}
```

By default, `.None` inherits `max_buffered_body_bytes`, even with a shared `RequestBodyBudget`. The two counters are separate. `.Some(0)` keeps writes on workers.

Count the whole framed reply or current piece, including the prefix already sent. A [64 KiB intermediate chunk](../../tests/server/writer_pressure/mixed/) costs 65,545 bytes. Include headers on the first piece and any closing framing and trailers on the last. A larger write keeps its worker. Under aggregate pressure the listener can close waiting replies. The target excludes active writes, application storage and socket queues. A host serving a socket directly manages its own scheduling.

## Taking an upload in pieces

```blood
@derive(Copy)
struct Size {}

impl wire.Handler for Size {
    fn handle(_app: Size, _req: wire.Request, mut res: wire.Response) { res.status = 500 }

    fn stream_request(_app: Size, _req: wire.Request) -> bool { true }

    fn handle_stream(_app: Size, _req: wire.Request, mut res: wire.Response, _length: Option<u64>,
        _read: (mut std.bytes.Bytes, wire.BodyRead) -> wire.BodyStep) {
        res.receive = .Some(wire.Receive {})
    }

    // Count the pieces in state, one byte for each.
    fn receive_piece(_app: Size, _req: wire.Request, _piece: [u8], last: bool, mut state: std.bytes.Bytes, mut res: wire.Response) -> bool {
        state.push_byte(1)
        if last { res.body.push_str("${state.len()}") }
        last
    }
}
```

The server calls `receive_piece` with what has arrived, and [a slow client does not hold a worker](../../spec/CONNECTIONS.md#what-if-a-handler-reads-its-upload-as-it-arrives) between two calls. Reading in `handle_stream` does.

- Return false to go on. Set `res` and return true to reply. The call with `last` set needs a reply. False there gives a 500.
- **Commit nothing before the last piece.** If the upload is cut, late or malformed, that call never comes.
- Trailers are in `req.trailers` on the last call.
- A reply before the end closes the connection.
- Any worker may make the next call. Keep what you need in `state`. Do not wait for events.
- The final reply may use `res.pieces`. It cannot use `res.receive` or `res.duplex()`.

[Tests](../../tests/library/received.py).

## Replying during an upload

Enable `allow_duplex: true` in `wire.ServerOptions`. Select streaming input for the request and call `res.duplex()` in `handle_stream`. The server flushes a chunked response head before it calls `produce_duplex`. Any bytes consumed in the first callback stay consumed.

Here is the two-byte exchange from the [runnable listener](../../bench/blood/duplex/main.blood). The client waits for the first echo before sending the second byte.

```blood
fn produce_duplex(_app: Echo, _req: wire.Request,
    transfer: (mut std.bytes.Bytes, wire.DuplexAction, [u8]) -> wire.DuplexStep) -> bool {
    let first = std.bytes.Bytes.new()
    let second = std.bytes.Bytes.new()
    let .Data(_) = transfer(mut first, .Read(1), b"") else { return false }
    let .Data(_) = transfer(mut second, .Read(1), first.view_of()) else { return false }
    let .Sent = transfer(mut first, .Write, second.view_of()) else { return false }
    transfer(mut second, .Drain, b"") is .End(_)
}
```

| Operation | Result |
|---|---|
| `.Read(n)`, positive n | Append up to n bytes and report `.Data(count)`, or return `.End(trailers)`. |
| `.Drain` | Discard remaining content and return `.End(trailers)` after the final blank line. |
| `.Write` | Leave the destination untouched and return `.Sent` on success. |

A nonempty outgoing slice sends and flushes one chunk. With a read or drain, the listener runs the write concurrently and waits for both. The slice stays borrowed until return. The lower-level `ServerProtocol.serve_connection` has no task service and flushes before reading. Use the listener when both directions may block.

After `.Failed`, stop. The incoming destination retains its previous bytes, but some output can already be visible. Returning true cannot revive a failed operation. Complete the request before finishing the response. See the [deadlines and completion rule](../../spec/DUPLEX-RESPONSE.md#what-does-blood-guarantee) and [repeatable checks](../../bench/blood/duplex).

## Forwarding a request to another server

`listen_forwarding` is a listener for a handler that sends requests to another server. `Handler.forward` says yes for each request that should go there, and adds the fields that you vouch for. It may answer others itself. Both bodies are streamed. The listener removes what must not travel, writes your fields last, and turns a failure into a status without detail. `Handler.forward_failed` tells you the reason. [The rules, an example and what is missing](../../spec/PROXY.md).

The pool is in a `Shared`, because all workers use it. Close it after the listener returns. A worker is held until the reply is written, and an upload takes one more thread, so the task runtime needs `1 + workers * 2`.

## Accepting a protocol switch

Both switches are disabled by default. To try them, replace the [example program](../../examples/blood/main.blood) with this loopback echo handler. It echoes opaque bytes for a configured CONNECT destination or an offered chat protocol. It opens no outbound connection.

```blood
namespace example

@derive(Copy)
priv struct SwitchEcho {}

impl wire.Handler for SwitchEcho {
    fn handle(_app: SwitchEcho, req: wire.Request, mut res: wire.Response) {
        if std.bytes.eq(req.method.view_of(), b"CONNECT") { res.accept_tunnel() }
        else if std.bytes.eq(req.path.view_of(), b"/chat") && req.upgrade_protocol is .Some(_) { res.accept_upgrade() }
        else { res.status = 404 }
    }

    fn handoff(_app: SwitchEcho, _req: wire.Request, read: (mut std.bytes.Bytes, u64) -> Option<u64>, write: [u8] -> bool) -> bool {
        let data = std.bytes.Bytes.new()
        loop {
            data.clear()
            let .Some(n) = read(mut data, 8192) else { return false }
            if n == 0 { return true }
            if !write(data.view_of()) { return false }
        }
    }
}

pub fn main() -> u8 fails { std.sys.IoError } {
    provide { std.sys.Host, std.tasks.PoolTasks, wire.OrdinaryClose } {
        let options = wire.ServerOptions {
            tunnel_authority: .Some("origin.test:443"),
            upgrade_protocol: .Some("chat/Ab"),
        }
        let args = std.os.args()
        if args.len() > 0 {
            let .Some(port) = wire.port_number(args[0]) else { return 2 }
            options.port = port
        }
        wire.listen(options, SwitchEcho {})?
        0
    }
}
```

CONNECT requires an exact target and Host match, including the configured port. By default, setting `upgrade_protocol` allows only GET with no body, transfer coding or expectation. To allow a POST upload too, configure both the method list and the upload policy.

```blood
let options = wire.ServerOptions {
    upgrade_protocol: .Some("chat/Ab"),
    upgrade_methods: ["GET", "POST"],
    allow_upgrade_with_body: true,
}
```

Method names are case-sensitive. The upload policy applies to **every** listed method. To permit uploads only on POST, list only POST or apply a narrower rule in the handler. CONNECT uses `tunnel_authority` separately.

`req.upgrade_protocol` identifies a candidate. The server can call `stream_request` before reserving memory or sending 100. In `handle` the body and trailers are ready. In `handle_stream`, read or drain through `.End` before calling `res.accept_upgrade()`. The last `.Data` completes a fixed-length body but leaves framing unread for chunks. A premature acceptance yields a closing 500. Failed reads keep their HTTP error. A buffered upload remains charged against the server's budget through `handoff`, which can inspect `req.body`. See the [two handler implementations](../../tests/server/upgrade/blood/main.blood) and [eligibility and consent rules](../../spec/HANDOFF.md#when-may-a-server-publish-the-channel).

The [Upgrade reader](handoff.blood) counts empty members across the entire field list. The [counter experiment](../../spec/HANDOFF.md#can-a-proved-helper-get-the-wrong-count) checks selected emitted instructions and shows why a per-line allowance changes the result.

The [handoff callback](server_handoff.blood) runs once after the switching head is written and flushed. A positive read limit appends up to that many bytes, draining read-ahead first. `.Some(0)` then means EOF and `.None` means failure. A write returns true after sending and flushing the slice. Returning false ends the exchange with an error. HTTP never resumes. Blood rejects retaining the write closure. Each callback occupies a worker. `handoff_timeout_ms` gives the head and subsequent I/O one elapsed budget, 5,000 ms by default. Cancellation and deadlines are cooperative and cannot interrupt application code that never returns to the library.

For a custom host, create one `wire.ServerProtocol.new(move options)?` to share the upload budget. Call `server.serve_connection(move peer, app, { => true })?` for direct TCP writes. The protocol owns shutdown and close. A buffered Net provider must supply a real flush callback that returns false on failure. The [scripted provider](../../tests/library/blood/server_handoff.blood) records exactly when the owner receives control.

Each listener and each protocol limits the request bytes it holds. To limit the whole process, create one budget and start the servers through it.

```blood
let budget = wire.RequestBodyBudget.new(134217728)
budget.listen(options, app)?
```

`budget.listen_gracefully(...)` and `budget.protocol(move options)?` take the same arguments as `wire.listen_gracefully` and `wire.ServerProtocol.new`. The capacity replaces `max_buffered_body_bytes` and must be at least `max_body_bytes`. The compiler checks that the budget outlives its servers. [One busy server can use all of it](../../spec/CONNECTIONS.md#what-if-one-process-runs-several-listeners). `budget.available()` reports the free bytes.

The pinned compiler refuses a function that serves connections and also forks itself to add workers. Fork a separate function for each worker, as the [test hosts](../../tests/library/blood/body_budget.blood) do.

### How many connections can several listeners own?

Give all listeners and hosted protocols in the same process one [shared budget](../../spec/CONNECTIONS.md#what-if-two-generations-need-the-same-connection-slots). Set the connection limit before sharing the budget.

```blood
let budget = wire.RequestBodyBudget.new(134217728).limit_connections(100)
let options = wire.ServerOptions { workers: 4, connections: 80 }
budget.listen(options, app)?
```

This listener reserves 80 slots including parked peers, leaving 20 for other owners. Each `serve_connection` through `budget.protocol(...)` takes one until the descriptor closes. A stop signal leaves the pool charged while the listener drains. Allow room for both generations when replacing a listener.

A shortfall returns `EAGAIN` before a bind, accept or HTTP read. Blood closes any descriptor moved into the call. Keep the original listening descriptor and pass a separate copy to `listen_on`. [The live check](../../tests/server/admission/connection_budget/) shows the host can still accept a queued client after a refusal.

`budget.available_connections()` reports a snapshot or `.None` when the shared limit is off. An explicit limit of zero refuses every owner. The connection count, buffered request bytes and runtime thread limits apply independently. Use `limit_connections` on the result of `with_pressure` to keep the same hard limit when pressure readings expire.

### How much memory should a deployment allow?

Allow 512 KiB per worker, plus the body budget. [How we measured it](../../spec/CONNECTIONS.md#how-much-memory-does-a-server-need). Buffered request bodies over 256 KiB go back to the system after the exchange. A response body that you build in `res.body` stays with the worker thread, so use `res.stream` for large ones.

On glibc, start the process with `MALLOC_ARENA_MAX=1`. Otherwise the C library keeps freed memory in a pool for each of many threads, and the process [grows slowly for hours](../../bench/soak/README.md#why-does-blood-grow). We measured no loss of speed.

### How many workers can I ask for?

A connection needs a worker only while a request is parsed and handled and while the client keeps taking the reply. [Slow requests](../../spec/CONNECTIONS.md#what-if-the-request-itself-is-slow) and [slow readers](../../spec/CONNECTIONS.md#what-if-the-client-reads-slowly) wait without one. A streaming handler keeps its worker. Each worker holds a runtime thread for as long as the listener runs. The runtime allows `max(256, 16 × CPUs)`, cut to a quarter of the process limit or of the container's `pids.max`, or to half of what the container has left if that is lower. It keeps two for itself. The listener uses at most three quarters of what remains and leaves the rest to your program. One of those threads watches over the workers. That leaves 189 workers on a four-CPU machine with no lower limit.

Asking for more fails with `EINVAL` on `workers` before the port is bound. Without the check, the extra workers never started and their clients connected and waited. Ordinary listeners always accept one worker. With `allow_duplex`, count two carriers per worker to leave room for a blocked writer alongside every reader. That gives 94 workers in the same example. The check applies to each listener separately. Account for other listeners and tasks sharing the pool.

The limit covers the whole process, and each listener checks only its own count. If you run several, keep the total within it. In a container that runs only this server, a process limit of 6 per worker plus 20 is enough.

## Stopping the listener

Create one `wire.Shutdown.new()` per generation. With `std.tasks.PoolTasks` installed, run the listener in a scoped task. The host can then wait for a signal and request a drain.

```blood
let control = wire.Shutdown.new()
scope {
    let server = fork { try wire.listen_gracefully(options, app, control, grace_ms) }
    if control.wait_bound() {
        wait_for_stop_signal()
        control.stop()
    }
    std.tasks.Task.join_ok(move server)
}
```

Supply the host's `wait_for_stop_signal` and handle the returned result, including bind failure. `stop()` signals the request. Use `wait_draining()` to observe listener closure. At grace expiry, the listener cancels its worker scope. Application waits must cooperate with cancellation. See the [runnable adapter](../../tests/library/blood/shutdown.blood) and [shutdown rules](../../spec/SHUTDOWN.md).

### Waiting for all workers

By default `wait_bound()` reports listener setup. To [wait for worker entry](../../spec/SHUTDOWN.md#can-a-blood-listener-accept-with-a-missing-worker), use `wire.Shutdown.with_startup(5000, .None)` in the example above. The guard and every request worker must enter before the first accept. For an inherited socket, `wire.Shutdown.with_startup(5000, .Some(3000))` also allows three seconds for preparation after startup. Each interval accepts 1 through 2,147,483,647 milliseconds.

If startup expires, `wait_bound()`, `wait_prepared()` and `wait_draining()` return false. The serving call returns a startup error after joining the tasks (`ETIMEDOUT` for expiry or `EAGAIN` for a stop, preparation or cancellation that wins during startup). The deadline limits admission. Joining may take longer. Once startup succeeds the usual preparation and grace rules apply.

### Serving a socket opened by the host

A supervisor can keep a listening TCP socket open across restarts. Set it to nonblocking **before** handing out duplicates and leave it that way. On POSIX the duplicates share this setting. Blood assumes the supplied socket is listening and nonblocking. A blocking accept can prevent shutdown.

Move a dedicated `std.os.Fd` into the [listener](shutdown.blood) in the serving task.

```blood
let result = wire.listen_on_gracefully(move listener, options, app, control, grace_ms)?
```

The host chooses the address and backlog. Blood ignores `options.port` and `options.backlog` here and checks the same worker, deadline and request limits as before. It closes its own descriptor on validation failure or drain. It never shuts down the shared listening socket. After `control.wait_draining()` returns true the old generation has stopped accepting. A replacement can take queued connections while earlier requests finish. The queue still has a finite backlog.

Use `wire.listen_on(move listener, options, app)?` for continuous service. Both functions also exist on `RequestBodyBudget` for sharing capacity within one process. Separate processes need separate budgets. See the [two-generation test host](../../tests/library/activation/blood/main.blood) and [handoff schedule](../../spec/ACTIVATION.md).

You can pass a `wire.Endpoints` table as `app` to `listen_on_gracefully`.
Build it with [`wire.endpoints`](endpoints.blood) in each generation.
The [handover host](../../tests/server/shutdown/handover/blood/host.blood)
uses `go plan` to run one worker and one connection per generation.
Its listener allows eight body bytes. Both buffered `POST /2` and streaming
`POST /4` allow three, so a declared length of four on `/2` gets a 413
before any 100 Continue or handler call. A successful echo includes the
generation that handled the request. For example, `n:xyz` means the
replacement read `xyz` from the client.

### Give established clients time to finish a request

Pass `wire.Shutdown.with_preparation(preparation_ms)` to
`listen_on_gracefully` when the supervisor wants a separate deadline
for handing over the accept queue. In the supervising task, after
`wait_bound()` succeeds and the replacement is ready to start accepting,
use the same control to request handover.

```blood
control.prepare()
if control.wait_prepared() {
    start_accepting_on_replacement()
}
```

The host supplies the replacement operation. A true result means the
old server gave up its descriptor. It can still serve existing peers.
Call `control.stop()` to end that window early, or wait for the interval
to expire or all workers to finish. Join the original serving task in
either case. The ordinary grace interval covers admitted work from
stop onward. Budget for both intervals and both processes.

The [two-process example](../../tests/server/shutdown/handover/blood/)
shows how to keep both original sockets. See the
[handover contract](../../spec/ACTIVATION.md#preparing-an-inherited-blood-listener)
for races, setup errors and the fallback with `Shutdown.new()`.

## Counting how exchanges end

Implement `Handler.ended` to learn why each exchange ended. [ServerMetrics](outcomes.blood) counts the outcomes. Keep one in the application, which already outlives the listener.

```blood
struct App { metrics: wire.ServerMetrics }

impl wire.Handler for App {
    fn ended(app: App, outcome: wire.ExchangeOutcome) { app.metrics.record(outcome) }
    fn listener_ended(app: App, outcome: wire.ListenerOutcome) {
        app.metrics.record_listener(outcome)
    }
    // ...
}
```

Read a total with `app.metrics.count(.Overloaded)`. The callback runs on the worker that served the exchange, so return promptly.

The outcomes match [the C# list](../csharp/Http11/README.md#counting-how-exchanges-end) except `HandlerTimeout`, because Blood handlers have no deadline. Each exchange counts once, for its first cause, and idle connections never count. A transport error comes before a callback's own failure, even if the callback claims success. A timeout reported by the host before our deadline is a `TransportFailed`. [Checks and altered builds](../../tests/library#how-did-each-exchange-end)

### Did the listener finish?

Read `app.metrics.listener_count(.TimedOut)` for the number of listeners
that exhausted grace. One expired listener can cancel many requests.
[The listener callback](shutdown.blood) runs on the calling task after
cleanup. It defaults to doing nothing. A failed bind or another returned
I/O error reports `Failed`. A graceful call reports `Drained` or `TimedOut`
on success. An [ordinary listener](listener.blood) returning normally
reports `Stopped`, with no claim about a grace period.

A listener using a shared body budget or a host-supplied descriptor still
reports once. Serving a single connection emits exchange reports only.
The callback belongs to `Handler`. The built-in projected and endpoint
adapters use its default implementation. Their callers can observe the
listener result directly. See [the shared check](../../spec/SHUTDOWN.md#which-results-agree-across-the-native-listeners).

## Protocol fixture

[main.blood](main.blood) starts the listener on `127.0.0.1:18095` or dispatches a client command. Build with `blood build -o wire` in this directory and run `./wire serve`.

- [fixture.blood](fixture.blood) runs the standalone origin. Follow `session` into [serve_exchanges](application.blood). Its `FixtureHead` layer selects special wire responses or hands an ordinary echo or health request to the shared application path.
- [request.blood](request.blood) parses request lines, fields and chunk sizes. [reply.blood](reply.blood) writes special fixture responses and supplies health metadata.
- [request_once.blood](request_once.blood) sends a single request. [exchange.blood](exchange.blood) manages multiple outstanding requests. [head.blood](head.blood) reads response heads.
- [transport.blood](transport.blood) handles socket readiness and deadlines. [handoff.blood](handoff.blood) transfers ownership after CONNECT or Upgrade.

The [Blood HTTP package comparison](../../comparison/blood-http) has its own build.
