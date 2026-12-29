[Implementations](../README.md) / **TLS**

# The TLS below our clients

A small Rust library that puts [rustls](https://github.com/rustls/rustls) with aws-lc behind [thirteen C functions](src/lib.rs). [The policy](../../spec/TLS.md#which-policy) is in it, once: versions, protocol name, roots, sessions. A language that calls it cannot turn a check off.

- **It never touches a socket and never waits.** The caller brings the bytes that arrived and takes the bytes to send. So deadlines and shutdown stay with the caller.
- **It can tell a quiet connection from one that has something for us.** `http11_tls_quiet` takes in tickets and new keys. It answers no if there is content, a close message or part of a record.
- **A panic does not cross into the caller.** The connection fails instead.

[The C# client](../csharp/ClientTls.cs), [the Blood client](blood/tls.blood) and, as an option, [the Rattle client](../rattle/tls) use it.

```sh
cargo build --release     # about 40 seconds the first time. It needs a C compiler and CMake
install -D target/release/libhttp11_tls.a target/static/libhttp11_tls.a     # for Blood
bash one-object.sh ../rattle/tls/libhttp11_tls_only.a                       # for Rattle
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

## How does Rattle use it?

[src/rattle/tls](../rattle/tls) is a crate of its own, `http11_tls`. Depend on it and on `http11`, and pass `TlsTransport` where a client takes a transport. For the clients that hold no thread for a request, `ClientTls` has `async_pool` and `async_hosts`. They use [a small interface](../rattle/src/client_layer.rs) of `http11` that knows nothing about TLS. [How to call it](../../examples/client/README.md#https).

- **A program that uses it has no verdict.** It calls foreign code. Without the crate nothing changes: `http11` does not depend on it.
- **Rattle never holds a pointer.** [A short Rust file](../rattle/tls/safe.rs) turns the C functions into functions on two opaque types. The unsafe code is there, in one place.
- **The library is one object with our names only.** It has Rust's standard library inside, and Rattle links foreign code with Rust's own. The two clash if both show their names. [one-object.sh](one-object.sh) hides them. It needs GNU `ld` and `objcopy`.
- **The default stack is enough.** Rattle keeps 100 KiB for foreign code on each thread. A handshake, a request and a reply passed with 32 KiB and failed with 24, with EC and RSA certificates.

**You must follow its releases.** rustls and aws-lc are part of the file, so an update of your system does not fix them. `Cargo.lock` has the versions.
