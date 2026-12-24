# HTTP/1.1 in Rattle

The [http11 library](src/lib.rs) exposes Server, ServerOptions, Request and Response. See the [standalone example](examples) for native and Rust builds. The library and fixture share a [phase reader](src/phase.rs). The former read_timeout option is split into header_timeout and body_timeout. Each covers one complete phase, including all refills. Defaults are 10 seconds for the head and 30 seconds for the body including trailers. The write timeout applies per blocking operation. The synchronous handler has no time limit.

Add optional response metadata to `Response.trailers` in order. The writer validates it before sending the head and selects chunked framing only for eligible requests. See the [handler example](../../examples#optional-response-trailers) and [delivery rules](../../spec/RESPONSE-TRAILERS.md#when-does-a-handler-send-trailers).

## Protocol fixture

The [native build](BUILD.bazel) compiles Rattle’s Rust dialect with the `contracts` feature. The `.rs` files contain the socket and protocol implementation. The `.rt` files define the verified components. A separate rustc compatibility build skips native verification.

- [main.rs](src/main.rs) starts eight workers on `127.0.0.1:18092`. Follow [serve](src/main.rs) into [session](src/main.rs) for the request loop.
- [message.rs](src/message.rs) parses message heads and bodies. [client.rs](src/client.rs) handles requests, uploads and pipelined responses.
- [handoff.rs](src/handoff.rs) handles CONNECT and Upgrade.

The eight native components cover [read budgets](clock/src/lib.rt), [line endings](lines/src/lib.rt), [transfer codings](chain/src/lib.rt), [framing](framing/src/lib.rt), [upload permission](grant/src/lib.rt), [205 content](reset/src/lib.rt), [buffered response writing](outbound/src/lib.rt) and [trailer name appends](declaration/src/lib.rt). The outbound component checks the [body plan](../../spec/OUTBOUND.md), [space reserved for generated fields](../../spec/SECTIONS.md#how-many-fields-can-a-handler-return), [serialized line widths](../../spec/RESPONSE-FIELDS.md) and [trailer selection](../../spec/RESPONSE-TRAILERS.md#what-did-we-prove-about-sending). Their proofs cover individual decisions. See the [build instructions and proof limits](../../evidence/NATIVE.md).

From the repository root in the provisioned workspace, run `./demo.sh --build` and then `./demo.sh serve rattle`.
