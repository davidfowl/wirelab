# HTTP/1.1 in Blood

[application.blood](application.blood) exports Request, Response, ServerOptions, Handler and listen. The [example](../../examples/blood) uses the package directly. Set `ServerOptions.workers` to bound simultaneous connections. Eight scoped tasks share the listener by default. Header, body and write deadlines apply to I/O. Handler execution has no deadline. [limits.blood](limits.blood) defines the profile ceilings.

Implement `wire.Handler` on a shareable type and provide `std.tasks.PoolTasks` at the entry point. This replaces the earlier callback API, which accepted closures capturing mutable state. The [stateful example](../../comparison/boundary/blood/main.blood) protects the map with a mutex during handler execution. The lock is released before response I/O. [How we check independent progress](../../spec/CONNECTIONS.md).

Add optional response metadata to `Response.trailers` in order. The writer validates it before sending the head and selects chunked framing only for eligible requests. See the [handler example](../../examples#optional-response-trailers) and [delivery rules](../../spec/RESPONSE-TRAILERS.md#when-does-a-handler-send-trailers).

## Protocol fixture

[main.blood](main.blood) starts the listener on `127.0.0.1:18095` or dispatches a client command. Build with `blood build -o wire` in this directory and run `./wire serve`.

- [server.blood](server.blood) owns each connection. Start in `session`, then follow `fields` and `body_in`.
- [request.blood](request.blood) parses request lines, fields and chunk sizes. [reply.blood](reply.blood) serializes responses.
- [request_once.blood](request_once.blood) sends a single request. [exchange.blood](exchange.blood) manages multiple outstanding requests. [head.blood](head.blood) reads response heads.
- [transport.blood](transport.blood) handles socket readiness and deadlines. [handoff.blood](handoff.blood) transfers ownership after CONNECT or Upgrade.

The [Blood HTTP package comparison](../../comparison/blood-http) has its own build.
