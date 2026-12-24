# HTTP/1.1 in Rattle

Start with the [standalone handler](examples). The [http11 library](src/lib.rs) exposes `Server`, `ServerOptions`, `Request` and `Response`. Pass your address to `Server::bind` and your handler to `Server::serve`. If your application already accepts connections, call `serve_connection` on an accepted TCP stream.

## Connection ownership

The library and the protocol fixture use the [same scoped workers and phase reader](src/phase.rs). Each worker owns one socket, reuses the request-line buffer and finishes one request before dispatching the next. Other workers can call the same handler concurrently. At capacity, additional clients wait in the kernel queue. [Independent progress tests](../../spec/CONNECTIONS.md) exercise that boundary.

| Library option | Default | Scope |
| --- | ---: | --- |
| `workers` | 8 | Simultaneous connection owners, including idle keep-alives |
| `accept_retry_delay` | 100 ms | Pause after accept failure. Interrupted calls retry immediately |
| `header_timeout` | 10 s | Start line and all headers, including refills |
| `body_timeout` | 30 s | Entire request body, including chunk framing and trailers |
| `write_timeout` | 30 s | Each blocking write |
| `max_requests` | 100 | Request count per connection |
| `max_body_bytes` | 16 MiB | Decoded request body per exchange |

The synchronous handler has no deadline. The public listener validates Upgrade syntax and supplies the headers to the handler. Only the [fixture](src/handoff.rs) selects its test protocol or opens a tunnel.

Add optional response metadata to `Response.trailers` in order. The writer validates it before sending the head and selects chunked framing only for eligible requests. See the [handler example](../../examples#optional-response-trailers) and [delivery rules](../../spec/RESPONSE-TRAILERS.md#when-does-a-handler-send-trailers).

## Protocol fixture

The [native build](BUILD.bazel) compiles Rattle’s Rust dialect with the `contracts` feature. The `.rs` files contain the socket and protocol implementation. The `.rt` files define the verified components. A separate rustc compatibility build skips native verification.

- [main.rs](src/main.rs) starts eight workers on `127.0.0.1:18092`. Follow [serve](src/main.rs) into [session](src/main.rs) for the request loop.
- [message.rs](src/message.rs) parses message heads and bodies. [client.rs](src/client.rs) handles requests, uploads and pipelined responses.
- [handoff.rs](src/handoff.rs) handles CONNECT and Upgrade.

The eight native components cover [read budgets](clock/src/lib.rt), [line endings](lines/src/lib.rt), [transfer codings](chain/src/lib.rt), [framing](framing/src/lib.rt), [upload permission](grant/src/lib.rt), [205 content](reset/src/lib.rt), [buffered response writing](outbound/src/lib.rt) and [trailer name appends](declaration/src/lib.rt). The outbound component checks the [body plan](../../spec/OUTBOUND.md), [space reserved for generated fields](../../spec/SECTIONS.md#how-many-fields-can-a-handler-return), [serialized line widths](../../spec/RESPONSE-FIELDS.md) and [trailer selection](../../spec/RESPONSE-TRAILERS.md#what-did-we-prove-about-sending). Their proofs cover individual decisions. See the [build instructions and proof limits](../../evidence/NATIVE.md).

From the repository root in the provisioned workspace, run `./demo.sh --build` and then `./demo.sh serve rattle`.
