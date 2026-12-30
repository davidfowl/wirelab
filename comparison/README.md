# Comparison implementations

The standalone HTTP/1.1 servers and clients live in [src](../src). This directory contains the reference programs used in experiments.

- [Feature parity](PARITY.md) compares the public APIs and runs two Early Hints through four clients.
- [Http11Probe and HTTP Arena](VALIDATION.md) compares two published checks with our consumer tests and the protocol rules behind them.
- [Duplex uploads](duplex/) check whether Go and Node can wait for the first reply byte before finishing an upload, then reuse the connection.
- [CONNECT through nginx](connect) checks distinct destinations and a closing 200 for all nine pairs.
- [Upgrade through nginx and Go](upgrade) checks whether replies survive a client half-close after two pipelined requests.
- [Production HTTP engines](boundary) covers trailers, pipelined reads and writes, HEAD, 205 and 304 on Kestrel, Go, Node, nginx and the three project libraries.
- [CVE tests](cve) sends our tests for published CVEs to nginx, Kestrel, Go and Node.
- [Conformance kit](kit) runs the server side of our kit against Go, Node, nginx and Kestrel and explains the first difference on each schedule.
- [Kestrel](kestrel) hosts the ASP.NET Core comparison server and .NET HTTP client.
- [Forward proxies](forward_proxies) sends our clients through Squid, Apache and Tinyproxy, open and with a login.
- [Reverse proxies](proxies) puts nginx, HAProxy, Apache and Go in front of our servers and tries to smuggle requests past them.
- [Blood HTTP](blood-http) exercises the packaged library.
- [Blood framing](blood-frame) implements the original restricted grammar for the [boundary regression](../tests/regression.py).
- [Response completion](eof) compares Go and h11 across 399 cuts, including a 103 and a chunked response with a trailer.
- [Go client](after_final.go) checks upload behavior after an early final response.

## Production server sources

[Browse all source submodules](sources) on GitHub. Each entry opens the revision reviewed for this project. A plain clone builds without downloading them.

| Submodule under `comparison/sources/` | Where to look |
|---|---|
| `aspnetcore` | Kestrel in `src/Servers/Kestrel` |
| `nginx` and `nginx-tests` | Server in `src/http` and the separate Perl test suite |
| `go` | Go's `src/net/http` implementation and tests |
| `caddy` | [Caddy review and advisory list](../evidence/CADDY.md) · server and reverse proxy in `modules/caddyhttp`, integration tests in `caddytest` |
| `node` and `llhttp` | Node's HTTP library and parallel tests, plus the parser's own repository |
| `httpd` | Apache HTTP Server in `modules/http` and `server` |
| `h11` | Python protocol state machine and tests under `h11` |
| `blood` | Historical `pkg/http` comparison library, separate from the compiler and our server |

### Code and tests to start with

| Server | Code | Tests to start with |
|---|---|---|
| Kestrel | [src/Servers/Kestrel/Core/src/Internal/Http](https://github.com/dotnet/aspnetcore/tree/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http) | [Body reads and timeout handling](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/MessageBodyTests.cs) |
| nginx | [src/http](https://github.com/nginx/nginx/tree/52f869bc2629281372a8cf5756881d467afec23b/src/http) | [Graceful shutdown with pipelined HEADs](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/http_keepalive_shutdown.t) |
| Go | [src/net/http/server.go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go) | [Read deadlines, shutdown and Early Hints](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go) |
| Caddy | [Deadline calculation](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/idletimeout.go#L67-L82) · [server shutdown](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/app.go#L870-L902) | [Upload cap](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/idletimeout_test.go#L532-L566) · [previous configuration](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/app_test.go#L34-L100) |
| Node | [lib/internal/http/server.js](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/internal/http/server.js) | [A timeout in the second pipelined request](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/test/parallel/test-http-server-request-timeout-pipelining.js) |

### Fetch the sources

Run from the repository root. Choose the smallest checkout that answers your question.

```sh
# One server and its tests
git submodule update --init --depth 1 -- comparison/sources/nginx comparison/sources/nginx-tests

# Caddy and its tests
git submodule update --init --depth 1 -- comparison/sources/caddy

# Or all pinned repositories, limited to the paths used for comparisons on first checkout
bash evidence/clone-sources.sh
python evidence/check-citations.py
```

For complete working trees in a fresh clone, use `git submodule update --init --depth 1 -- comparison/sources`. This checks out all files at each pinned revision and can take substantially more disk space. The helper leaves existing full checkouts full. To expand a sparse checkout later, run `git -C comparison/sources/go sparse-checkout disable`.

After pulling, use the same initialization command to update the sources you need. `git submodule status` prefixes an uninitialized path with `-` and a different revision with `+`. The [lockfile](../evidence/sources.lock) lists the sparse paths and revisions. [Pin maintenance](../CONTRIBUTING.md#how-can-i-compare-a-production-server) explains the checks. Older sibling checkouts in `../comparisons/` are left untouched.

For example, [Go's Early Hints test](PARITY.md#a-feature-that-passes-on-the-wire-and-is-missing-from-the-api) inspired a loopback comparison that checks both interim headers and a second request. Seeing the right final response still leaves a question for the application. Could it observe each hint?

A source pin identifies what we read. A [live comparison](boundary/README.md) also records which binary ran, its configuration and which effects were observable. The checked-out source may differ from an installed release.
