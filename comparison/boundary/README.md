[Specification guide](../../spec) / **Production comparison**

# Can the server read another request after a trailer?

**57 cases on each of seven servers.** All seven passed the same 35 sequential exchanges, four two-request pipelines, two replacement pipelines and 16 eight-request histories. Each application stores bytes under a new URL with PUT and reads them back with GET. We check response order, framing and **which version of the bytes** comes back.

## What we observed

The table isolates the first 35 cases. They check whether an application can distinguish an actual trailer from a similarly named initial field or an announcement.

| HTTP engine | Application used | Correct payload and successor | Trailer signal from the handler |
| --- | --- | ---: | --- |
| Kestrel · ASP.NET Core 11.0.1 | [ASP.NET Core handler](kestrel/Program.cs) | 35/35 | 28 present, 7 absent via `GetTrailer` |
| Go 1.27.5 · net/http | [Go handler](origin.go) | 35/35 | 28 present, 7 absent via `Request.Trailer` |
| Node v24.22.3 · node:http | [Node handler](origin.mjs) | 35/35 | 28 present, 7 absent via `request.trailers` |
| nginx 1.31.12 | [WebDAV PUT](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_dav_module.c#L173-L179) and static GET | 35/35 | Unobserved through this fixture |
| Project C# · .NET 11 | [C# store](csharp/Program.cs) | 35/35 | 28 present, 7 absent |
| Project Blood · 0.0.19 | [Blood store](blood/main.blood) | 35/35 | 28 present, 7 absent |
| Project native Rattle | [Rattle store](../../src/rattle/examples/store.rs) | 35/35 | 28 present, 7 absent |

Six handlers checked for an `X-Note` trailer with the exact value `end` **after reading the body to completion**. Each returned `X-Observed-Note: yes` for all 28 matches and omitted it for all seven other cases. The WebDAV fixture gives us no way to observe the trailer. A successful GET only demonstrates that nginx stored the right bytes and could read another request.

## What went over the wire

Each of these 35 cases uses a fresh TCP connection and two HTTP/1.1 exchanges. The [driver](run.py) waits for the first response before sending GET. It has no connection pool or reconnect logic.

| Body encoding | Cases | Why include it? |
| --- | ---: | --- |
| `Content-Length: 3` | 1 | Establish the expected content without chunk framing. |
| Two chunks containing `a` and `\r\n` | 1 | The entire second chunk looks like a delimiter. |
| One chunk with a valid `;id=1` extension | 1 | Metadata must stay out of the content. |
| [The guide's 25 bytes](../../spec/README.md#follow-the-bytes), with `Trailer: X-Note` declared | 26 | Put the write boundary at each possible position, including before and after the body. |
| [Header and trailer controls](../../tests/library/boundaries.py) | 6 | Two matches and four nonmatches isolate the section, name and value. |

The most revealing pair swaps `end` and `begin` between a header and a trailer with the same name. The payload and next response stay identical. Only the trailer should determine the signal. The [six examples](../../spec/TRAILERS.md#what-the-handler-sees) explain why the original Blood reader missed a match.

Each server must return 201 for PUT, then 200 with exactly the three content bytes for GET. Earlier runs used a POST echo for the project libraries. [The echo tests](../../tests/library/boundaries.py) still check truncated input and immediate reuse separately.

These observations concern valid requests in a local configuration. They say nothing about the relative speed, security, handling of malformed input or production capacity of these servers. Two writes can become one TCP read.

## Four pipelined cases

The 35 cases above wait for the first response. We ran four additional cases per engine. The client sends the GET immediately after the upload bytes in the same write. In the last two it withholds the upload until it reads 100 Continue.

| Upload | Wait for 100? | Statuses on all seven |
| --- | --- | --- |
| Fixed length | No | 201, 200 |
| Chunked with trailer | No | 201, 200 |
| Fixed length | Yes | 100, 201, 200 |
| Chunked with trailer | Yes | 100, 201, 200 |

All seven passed after we fixed a race in our Node application. The [driver](run.py) keeps one buffered reader for the entire conversation so it can observe the interim response, both final bodies and EOF. [RFC 9112 §9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2) explains when to pipeline. PUT is idempotent.

## Does the second GET see the replacement?

For each engine we send four requests in a single write. The first PUT creates a resource, the next replaces it. Both GETs have the same status and body length.

| Request | Required final status | Required content in hex |
| --- | ---: | --- |
| PUT /item | 201 | empty |
| GET /item | 200 | `61 0d 0a` |
| PUT /item | 204 | empty |
| GET /item | 200 | `ff 00 62` |

We run this twice, swapping which PUT uses a fixed length and which uses chunks with a trailer. A 204 cannot carry Content-Length or Transfer-Encoding. Reading even one extra body byte there would consume the start of the last response.

The final 16 cases send **eight requests on one connection**. PUT creates two keys, then two PUT/GET pairs independently select either key for each operation. A GET for each key finishes the pipeline. Four binary choices give 16 histories. Every stored version has a distinct first byte and ends in CRLF.

[Lean](../../lean/EmitPipeline.lean) generates the requests and expected replies. An [independent Python check](histories.py) reconstructs all 16 inputs and outcomes before sending any traffic. The [proof and TLA+ replay](../../spec/PIPELINING.md#when-both-gets-return-200) show why matching status and length is insufficient.

## How upstream tests shaped the experiment

* [Go's trailer tests](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer_test.go#L19-L43) distinguish reading data from completing the body. This motivated our [incomplete-prefix checks](../../tests/library/boundaries.py).
* [Kestrel's field and completion callbacks](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpProtocol.cs#L564-L590) motivated checking what a handler can observe after completion.
* [nginx's chunked output filter](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_chunked_filter_module.c#L231-L324) writes trailers at the end of output. This led to a separate [round-trip obligation](../../spec/TRAILERS.md) for a sender.
* [Node's keep-alive test](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/test/parallel/test-http-server-headers-timeout-keepalive.js#L45-L99) asks what happens on a later request. We varied timing in a [separate experiment](../../spec/TEARDOWN.md#one-budget-across-many-reads).

The source links identify the revisions we read. The version column identifies the executables used in the local run.

## Where production code takes different approaches

A useful comparison also shows where we should expect differences. Consider a request line ending in `HTTP/1.2`. [Kestrel’s test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/HttpParserTests.cs#L640-L649) expects 505. [nginx’s request parser](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_parse.c#L749-L822) checks the major digit and accumulates the minor number. A parser reaching that state alone cannot tell us the response the server will send.

We follow [RFC 9110 §6.2](https://www.rfc-editor.org/rfc/rfc9110#section-6.2) by interpreting a higher single-digit minor in the same major version under HTTP/1.1 semantics. Our [start-line chapter](../../spec/START-LINES.md) records the local choice and its limits. This comparison comes from source and upstream tests. The 57 live cases above all use HTTP/1.1.

## Reproduce the run

Use Linux with Python 3.10 or newer, Git, a C toolchain, Make, Go, Node and the [pinned .NET SDK](../../global.json). From the repository root, point the build script at a local nginx Git checkout containing commit `52f869bc2629281372a8cf5756881d467afec23b`. It exports that revision into a new build directory. The checkout stays unchanged.

```sh
out=$(mktemp -d)
dotnet build comparison/boundary/kestrel -c Release
go build -o "$out/origin" comparison/boundary/origin.go
bash comparison/boundary/build-nginx.sh ../comparisons/nginx "$out/nginx"
python comparison/boundary/run.py --go-origin "$out/origin" --nginx "$out/nginx/objs/nginx"
```

The command above runs 41 cases on the four production engines. For all 57 cases on all seven, keep the same shell and use the [project toolchains](../../docs/guide.md#toolchains).

```sh
source env.sh
dotnet build comparison/boundary/csharp -c Release
(cd comparison/boundary/blood && blood check && blood lint && blood build -o store)
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :store)
python comparison/boundary/run.py --go-origin "$out/origin" --nginx "$out/nginx/objs/nginx" --include-libraries --histories
```

For the project libraries alone, use `python comparison/boundary/run.py --libraries-only --histories` after building the three stores. The runner uses ports 18121–18124 for production engines and 18125–18127 for the libraries. It creates a temporary nginx document root and stops each listener. The in-memory applications retain test keys for the life of the process. They are loopback fixtures with no persistence or eviction policy.
