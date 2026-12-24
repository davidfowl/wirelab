# HTTP/1.1 in Blood

The [client API](connection.blood) accepts an owned descriptor and sends one `ClientRequest` at a time. It requires a Tasks provider to read responses during blocked uploads. See the [client application](../../examples/client#blood) for effects, cleanup and response ownership.

Use [open_tunnel or upgrade](../../examples/client#taking-ownership-in-blood) for a protocol change. The [new owner](client_handoff.blood) takes the descriptor and the unread suffix together. Only local validation failure returns the original client. The [decision](handoff.blood) is shared with the direct fixture. [Lean checks the extracted thresholds](../../spec/HANDOFF.md#what-did-841-handoff-tests-miss) against the same rule used for Rattle.

To exercise the client without a socket, supply the `std.sys.Net` effect inside `provide`. The [controlled reader](../../tests/library/blood/window.blood) uses a virtual descriptor confined to that layer. It appends at most one scripted block per `recv_upto` and counts bytes written. A read can return zero or fail with an I/O error. The [publication test](../../spec/CLIENT-EOF.md#did-the-client-see-eof-or-an-error) checks that distinction through `ClientConnection.send`. It does not exercise the host poller.

The [handler API](application.blood) defines `Request`, `Response` and `Handler`. The [listener](listener.blood) exports `ServerOptions` and `listen`. Start with the [example application](../../examples/blood).

Eight scoped workers share a loopback listener by default. Each owns one connection at a time. `max_body_bytes` limits each request to 16 MiB by default. `max_buffered_body_bytes` sets a [shared reservation limit](../../spec/CONNECTIONS.md#how-much-body-data-may-a-listener-admit) of 128 MiB by default. A chunked upload reserves the per-request limit. Header, body and write deadlines apply to I/O. Handler execution has no deadline. `drain_timeout_ms` bounds the wait for late bytes after shutdown and `accept_retry_ms` controls the delay after an accept error. See [limits.blood](limits.blood) for the profile ceilings.

The parser uses a [request policy](request.blood) selected at compile time. Public handlers receive the validated target and ordered fields. The [loopback fixture](fixture.blood) supplies its own resource table, conditional headers and CONNECT destination policy. Its four workers use the same bind, accept, retry and drain code. The public listener uses scoped forks because Blood’s `run_workers` groups indices above 64 onto sequential runs. A worker waiting for a connection may never return to serve the next index. A request for `/health` has no special meaning to a library handler.

Implement `wire.Handler` on a shareable type and provide `std.tasks.PoolTasks` at the entry point. This replaces the earlier callback API, which accepted closures capturing mutable state. The [stateful example](../../comparison/boundary/blood/main.blood) protects the map with a mutex during handler execution. The lock is released before response I/O. [How we check independent progress](../../spec/CONNECTIONS.md).

Add optional response metadata to `Response.trailers` in order. The writer validates it before sending the head and selects chunked framing only for eligible requests. See the [handler example](../../examples#optional-response-trailers) and [delivery rules](../../spec/RESPONSE-TRAILERS.md#when-does-a-handler-send-trailers).

Buffered handlers build the full body in `Response.body`. For a fixed-length response, the writer appends the body to the encoded head if it fits in the spare buffer capacity. Otherwise it passes both buffers to `Net.send_vectored2`, avoiding a second body copy. A short write resumes at the first unsent byte under the original deadline. Buffered chunked responses still assemble the body and trailer block in the output buffer.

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

## Protocol fixture

[main.blood](main.blood) starts the listener on `127.0.0.1:18095` or dispatches a client command. Build with `blood build -o wire` in this directory and run `./wire serve`.

- [fixture.blood](fixture.blood) runs the standalone origin. Follow `session` into the [shared reader](server.blood) for `fields` and `body_in`.
- [request.blood](request.blood) parses request lines, fields and chunk sizes. [reply.blood](reply.blood) serializes responses.
- [request_once.blood](request_once.blood) sends a single request. [exchange.blood](exchange.blood) manages multiple outstanding requests. [head.blood](head.blood) reads response heads.
- [transport.blood](transport.blood) handles socket readiness and deadlines. [handoff.blood](handoff.blood) transfers ownership after CONNECT or Upgrade.

The [Blood HTTP package comparison](../../comparison/blood-http) has its own build.
