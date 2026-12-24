# Comparison implementations

The standalone HTTP/1.1 servers and clients live in [src](../src). This directory contains the reference programs used in experiments.

- [Feature parity](PARITY.md) compares the public APIs and runs two Early Hints through four clients.
- [Http11Probe and HTTP Arena](VALIDATION.md) compares two published checks with our consumer tests and the protocol rules behind them.
- [CONNECT through nginx](connect) checks distinct destinations and a closing 200 for all nine pairs.
- [Upgrade through nginx and Go](upgrade) checks whether replies survive a client half-close after two pipelined requests.
- [Production HTTP engines](boundary) covers trailers, pipelined reads and writes, HEAD, 205 and 304 on Kestrel, Go, Node, nginx and the three project libraries.
- [Kestrel](kestrel) hosts the ASP.NET Core comparison server and .NET HTTP client.
- [Blood HTTP](blood-http) exercises the packaged library.
- [Blood framing](blood-frame) implements the original restricted grammar for the [boundary regression](../tests/regression.py).
- [Response completion](eof) compares Go and h11 across 399 cuts, including a 103 and a chunked response with a trailer.
- [Go client](after_final.go) checks upload behavior after an early final response.

## Production server sources

The links below work without a local checkout. The [source lockfile](../evidence/sources.lock) records the Git revision and paths for each upstream repository. These are comparison sources only. They are optional for building our libraries.

| Server | Code | Tests to start with |
|---|---|---|
| Kestrel | [src/Servers/Kestrel/Core/src/Internal/Http](https://github.com/dotnet/aspnetcore/tree/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http) | [Body reads and timeout handling](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/MessageBodyTests.cs) |
| nginx | [src/http](https://github.com/nginx/nginx/tree/52f869bc2629281372a8cf5756881d467afec23b/src/http) | [Graceful shutdown with pipelined HEADs](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/http_keepalive_shutdown.t) |
| Go | [src/net/http/server.go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go) | [Read deadlines, shutdown and Early Hints](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go) |
| Node | [lib/internal/http/server.js](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/internal/http/server.js) | [A timeout in the second pipelined request](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/test/parallel/test-http-server-request-timeout-pipelining.js) |

For local searches, run this from the repository root. It creates or updates sparse checkouts in `../comparisons/` for all entries, including nginx-tests and Node’s llhttp parser. On a shared machine, check for existing work there first. The script changes those checkouts to the locked revisions.

```sh
bash evidence/clone-sources.sh
```

For example, [Go's Early Hints test](PARITY.md#a-feature-that-passes-on-the-wire-and-is-missing-from-the-api) inspired a loopback comparison that checks both interim headers and a second request. Seeing the right final response still leaves a question for the application. Could it observe each hint?

A source pin identifies what we read. A [live comparison](boundary/README.md) also records which binary ran, its configuration and which effects were observable. The checked-out source may differ from an installed release.
