[Implementations](../README.md) / **TLS**

# The TLS below our clients

A small Rust library that puts [rustls](https://github.com/rustls/rustls) with aws-lc behind [twelve C functions](src/lib.rs). [The policy](../../spec/TLS.md#which-policy) is in it, once: versions, protocol name, roots, sessions. A language that calls it cannot turn a check off.

- **It never touches a socket and never waits.** The caller brings the bytes that arrived and takes the bytes to send. So deadlines and shutdown stay with the caller.
- **It can tell a quiet connection from one that has something for us.** `http11_tls_quiet` takes in tickets and new keys. It answers no if there is content, a close message or part of a record.
- **A panic does not cross into the caller.** The connection fails instead.

Today only [the C# client](../csharp/ClientTls.cs) uses it. Blood is next.

```sh
cargo build --release     # about 40 seconds the first time. It needs a C compiler and CMake
cargo test --release
```

Then build your C# program. The library is copied beside it, also for Native AOT. **Only Linux x64 is tried.** The project file looks for `libhttp11_tls.so`, so other systems need a line of their own.

**You must follow its releases.** rustls and aws-lc are part of the file, so an update of your system does not fix them. `Cargo.lock` has the versions.
