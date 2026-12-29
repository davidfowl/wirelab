[Benchmarks](../README.md) / **TLS**

# What does TLS cost with each library?

These programs gave the numbers in [our proposal](../../spec/TLS.md#what-does-it-cost). They are not part of any server or client.

```
python3 bench/tls/run.py --rounds 5
```

It needs Rust, .NET 11, `openssl`, a C compiler, Perl and CMake, and about two minutes on a quiet Linux machine once the libraries are built. It writes [costs.csv](costs.csv) and [places.csv](places.csv). The recorded run is from 29 December 2026, on four processors of a virtual machine, so compare the rows and not the numbers with those of another machine.

| Program | What it does |
|---|---|
| [tls-cost](rust/src/main.rs) | Handshakes, small and large messages and idle memory for rustls and OpenSSL, without a network |
| [TlsCost](csharp/Program.cs) | The same for the two ways of .NET. With `ending` it cuts a connection below each of them |
| [ending](rust/src/bin/ending.rs) | Cuts a connection below rustls and OpenSSL |
| [place](rust/src/bin/place.rs) | A request over loopback without TLS, with TLS in the server, and with TLS in a second process |
| [blood](blood) | One request from Blood through rustls. Not measured |
| [apart.py](apart.py) | [Why `SslStream` is slow](../../spec/TLS.md#why-is-sslstream-slow): the same work with one thing changed at a time. It writes [apart.csv](apart.csv) |
| [sockets.py](sockets.py) | A small [C# server](csharp/Serve.cs) over loopback with four ways to do TLS, and [its clients](rust/src/bin/load.rs). It writes [sockets.csv](sockets.csv) |
| [blood_tls](blood_tls) | The work of `tls-cost` with Blood's own TLS |

**What this does not show.** The handshakes use one kind of certificate. No program loses packets or serves many connections at once. `SslStream` moves its bytes through a stream in memory, and that is part of its cost in the first two tables. In `sockets.py` the clients ask only for X25519, and in the others the C# program lets each library choose its key exchange.

## How do I build rustls for Blood and C#?

`run.py` does not need it. The Blood program and `apart.py` do, and `sockets.py` uses what `apart.py` built. `apart.py` also needs `blood` and the headers of the system's OpenSSL. Build [rustls-ffi 0.15.8](https://crates.io/crates/rustls-ffi/0.15.8) first:

```
cargo rustc --release --crate-type staticlib      # in the unpacked crate
mkdir -p bench/tls/blood/native
cp target/release/librustls_ffi.a src/rustls.h bench/tls/blood/native/
```

Then `blood build -o get` in `bench/tls/blood`, and `./get PORT ca.pem origin.test`. [certificates.sh](certificates.sh) makes the certificates in the folder that you name.
