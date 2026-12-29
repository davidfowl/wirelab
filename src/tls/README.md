[Implementations](../README.md) / **TLS**

# The TLS below our clients

A small Rust library that puts [rustls](https://github.com/rustls/rustls) with aws-lc behind [thirteen C functions](src/lib.rs). [The policy](../../spec/TLS.md#which-policy) is in it, once: versions, protocol name, roots, sessions. A language that calls it cannot turn a check off.

- **It never touches a socket and never waits.** The caller brings the bytes that arrived and takes the bytes to send. So deadlines and shutdown stay with the caller.
- **It can tell a quiet connection from one that has something for us.** `http11_tls_quiet` takes in tickets and new keys. It answers no if there is content, a close message or part of a record.
- **A panic does not cross into the caller.** The connection fails instead.

[The C# client](../csharp/ClientTls.cs) and [the Blood client](blood/tls.blood) use it.

```sh
cargo build --release     # about 40 seconds the first time. It needs a C compiler and CMake
install -D target/release/libhttp11_tls.a target/static/libhttp11_tls.a     # for Blood
cargo test --release
```

**Only Linux x64 is tried.** Other systems need lines of their own in the two project files.

## How does C# use it?

Build your program after the library. A copy of `libhttp11_tls.so` goes beside it, also for Native AOT. [How to call it](../../examples/client/README.md#https). Without it the client takes [`SslStream`](../../spec/TLS.md#what-if-our-library-cannot-load).

## How does Blood use it?

This folder is also a Blood package, `https`. Its library becomes part of your program. The client has no code of its own for TLS. It works on Blood's service for the network, and `Https` is a layer over that service.

- **A connection counts as open only after the handshake.** That includes the check of the certificate, so before it no request can leave.
- **Set `secure: true` in `ClientOptions`.** Then the client sends nothing if you forget the layer.
- **`ClientTls.new` is for one host.** Every connection opened under the layer goes there, so use one `ClientTls` and one `provide` for each. Descriptors that a server accepts are left alone.
- **`ClientTls.many` is for [a client of many hosts](../../spec/CLIENT-HOSTS.md#can-it-speak-https).** The client names the host of each connection.
- **Your package needs `ffi: Ffi {}`** if it provides the layer outside `main`.

**You must follow its releases.** rustls and aws-lc are part of the file, so an update of your system does not fix them. `Cargo.lock` has the versions.
