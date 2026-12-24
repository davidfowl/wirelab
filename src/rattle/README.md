# HTTP/1.1 in Rattle

The [http11 library](src/lib.rs) exposes Server, ServerOptions, Request and Response. See the [standalone example](examples) for native and Rust builds. Timeouts apply to individual blocking I/O operations. A slow peer can extend total elapsed time. The synchronous handler has no time limit.

## Protocol fixture

The [native build](BUILD.bazel) compiles Rattle’s Rust dialect with the `contracts` feature. The `.rs` files contain the socket and protocol implementation. The `.rt` files define the verified components. A separate rustc compatibility build skips native verification.

- [main.rs](src/main.rs) starts eight workers on `127.0.0.1:18092`. Follow [serve](src/main.rs) into [session](src/main.rs) for the request loop.
- [message.rs](src/message.rs) parses message heads and bodies. [client.rs](src/client.rs) handles requests, uploads and pipelined responses.
- [handoff.rs](src/handoff.rs) handles CONNECT and Upgrade.

The five native components cover [line endings](lines/src/lib.rt), [transfer codings](chain/src/lib.rt), [framing](framing/src/lib.rt), [upload permission](grant/src/lib.rt) and [205 content](reset/src/lib.rt). Their proofs cover individual decisions. See the [build instructions and proof limits](../../evidence/NATIVE.md).

From the repository root in the provisioned workspace, run `./demo.sh --build` and then `./demo.sh serve rattle`.
