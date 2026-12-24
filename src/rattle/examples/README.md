# Rattle handler

With the [native toolchain](../../../docs/guide.md#toolchains), build the consumer and its library from the repository root.

```sh
(cd src/rattle && bazel build :hello)
src/rattle/bazel-bin/hello 8080
```

[hello.rs](hello.rs) takes ownership of the request and can move the body directly into the response. The [library](../src/lib.rs) shares a synchronous `Fn(Request) -> Response + Sync` across eight scoped workers by default. Configure `ServerOptions.workers` to change the [connection limit](../../../spec/CONNECTIONS.md). The single-connection method still accepts `FnMut`. [store.rs](store.rs) uses a mutex for shared state and releases the guard before socket I/O. Build it with `bazel build :store` and pass a port as its first argument. See the [pipeline comparison](../../../comparison/boundary).

For the Rust compatibility build, use an edition 2024 compiler. This path skips Rattle contract checking.

```sh
out=$(mktemp -d)
rustc --edition=2024 -A dead_code --crate-name http11 --crate-type=lib src/rattle/src/lib.rs -o "$out/libhttp11.rlib"
rustc --edition=2024 src/rattle/examples/hello.rs --extern http11="$out/libhttp11.rlib" -o "$out/hello"
"$out/hello" 8080
```
