# How close are the public libraries to other HTTP/1.1 stacks?

**We have demonstrated interoperability for particular exchanges. We have not established feature parity or a security ranking.** Compare the role an application actually needs. Kestrel is a server, Go supplies both roles, and nginx also forwards messages. A reverse proxy has obligations that an origin never encounters. The comparison below concerns HTTP/1.1 only.

[Seven servers on one workload](../bench/servers) compares CPU, resident memory, latency and wire behavior for nginx, Go, Node, Kestrel and all three project servers.

## A feature that passes on the wire and is missing from the API

A Go server sends two 103 Early Hints sections. The first has one Link, the second has two. The handler explicitly removes Link before returning a 200. A second GET receives another 200. The [Go test](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L7251-L7269) motivated [our loopback comparison](hints/main.go). We added a distinct final field and a second request.

```mermaid
sequenceDiagram
    participant S as Go origin
    participant C as Client
    participant A as Application
    C->>S: GET /1
    S-->>C: 103 Link a
    C-->>A: Go trace sees a
    S-->>C: 103 Link a, Link b
    C-->>A: Go trace sees a and b
    S-->>C: 200 X-Result /1
    C-->>A: All four clients return /1 without Link
    C->>S: GET /2
    S-->>C: 200 X-Result /2
    C-->>A: All four clients return /2 without Link
```

Build the [three client examples](../examples/client) and run from the repository root with Go 1.27.5.

```sh
go run comparison/hints/main.go
```

On loopback the Go trace received both sections in order. Blood, native Rattle and .NET 11 each published the right final fields and bodies with no leaked Link. The public examples print the final and trailer sections. Inspection of the underlying [C#](../src/csharp/Response.cs), [Blood](../src/blood/connection.blood) and [Rattle](../src/rattle/src/connection.rs) APIs established that a callback was missing then. The wire test alone cannot tell whether a callback exists. All three have one now.

[RFC 9110 §15.2](https://www.rfc-editor.org/rfc/rfc9110#section-15.2) requires clients to handle informational responses. It permits ignoring unexpected ones. [RFC 9112 §9.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.2) keeps the request outstanding. Exposing a hint to application code is an additional capability. A server can also implement the protocol without generating optional hints.

## What would close the gaps?

Each reference points to the source revision inspected. These are selected comparisons. They are independent of the [RFC acceptance matrix](../docs/COVERAGE.md). A package-level convenience or local deployment policy does not become an RFC requirement because another product offers it.

| Role and reference | Current public boundary in all three | Acceptance test for the next capability |
|---|---|---|
| Server informational replies. [Node writeEarlyHints](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/internal/http/server.js#L406) and [Go WriteHeader](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L148-L162) | All three support 100 and 101. [All three](../spec/EARLY-HINTS.md) can send repeated 103s, and none sends one to an HTTP/1.0 client. | Run the Go trace client against each project origin. Observe both snapshots before the final response. Fail a hint write and check that a second status cannot follow a partial head. |
| Client informational delivery. [Go trace](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/httptrace/trace.go#L108-L112) | [All three clients](../examples/client/README.md#see-early-hints-as-they-arrive) call a function with each interim reply, within the same limit of 16. The C# connection pool does too. The async pools of Blood and Rattle do not offer it. | [Done](../tests/library/interim.py) for one request, an upload, a 100 wait, and HEAD with a queued GET. Next, offer it in the async pools. |
| Client request trailers. [Go Request.Trailer](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/request.go#L343-L365) | A handler can receive request trailers, and [all three clients](../spec/UPLOAD-SOURCE.md#what-if-you-know-something-only-at-the-end) can send them after a chunked upload. A caller announces the names first. Only `X-` fields, `Content-Digest`, `Repr-Digest` and `Server-Timing` are allowed. Go refuses [three framing names](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer.go#L318-L326) and allows the rest. | [Done](../tests/library/upload_trailers.py) for all nine pairs of our clients and servers. Next, let a caller read the trailers of a reply as an upload is still going. |
| Forward proxy request targets. [Go WriteProxy](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/request.go#L667-L676) | [All three clients](../examples/client#sending-a-request-through-a-forward-proxy) emit absolute-form for explicit HTTP destinations. The [Go comparison](forward) distinguishes server-wide OPTIONS from root. | Test against real forward proxies, including 407, credential scope and last-hop target rewriting. |
| Server concurrent request and response streams. [Go EnableFullDuplex](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L516) | [C#](../spec/DUPLEX-RESPONSE.md) and the [Blood listener](../bench/blood/duplex/) support overlapping input and output. Hosted Blood writes first. [Native Rattle](../spec/DUPLEX-RESPONSE.md#what-does-rattle-guarantee) keeps the original reader and offers [one scoped TCP writer](../src/rattle/src/duplex.rs) during the upload. The [same wire cases](../tests/library/duplex.py) pass on all three. | [Go and Node](duplex/) waited for the first response byte before finishing each of 12 direct uploads on RC4, then reused the connection. [Behind nginx](duplex/#what-changed-behind-nginx), all 12 first acknowledgements arrived. The six uploads with request trailers failed the body check. Exercise cancellation in each direction. Verify the next request never consumes incomplete content. |
| Client connection management. [Go Transport](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport.go#L64-L91) | Callers own connection selection. One reusable connection supports a bounded pipeline. The [retry experiments](../evidence/RETRY.md) do not deliver a pool. | Use distinct origins and limits. Check idle expiry, cancellation while waiting, stale connections, no cross-origin reuse and no replay of an unrepeatable upload. |
| Server Upgrade with an upload. [Kestrel reader and tests](../spec/HANDOFF.md#can-a-post-become-a-protocol-switch) | Kestrel keeps these requests in HTTP. All three project servers default to bodyless GET for Upgrade and allow completed uploads by explicit opt-in. | Repeat the delayed trailer test during listener shutdown. Check that no HTTP reader and protocol callback own the same bytes. |
| Server resource policies. [Kestrel request size](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/KestrelServerLimits.cs#L149-L160) and [data rate](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/KestrelServerLimits.cs#L354-L366) | Fixed body ceilings, phase deadlines and aggregate reservations for buffered requests. These policies can reject a large, steadily progressing transfer. | Document supported sizes and rates. Compare a healthy long stream with an idle stream under the same concurrency and memory budget. Measure progress of unrelated clients and recovery. |

The request serializers are [C#](../src/csharp/ClientWire.cs), [Blood](../src/blood/connection.blood) and [native Rattle](../src/rattle/src/connection.rs). The handler contracts are [C#](../src/csharp/HttpServer.cs), [Blood](../src/blood/application.blood) and [native Rattle](../src/rattle/src/lib.rs). Separate direct fixtures exercise other behaviors. Counting those as public features would overstate coverage.

## How would we know the approach helped?

Start with a named role, a workload and a specific failure class. Freeze reference versions, options, supported inputs and acceptance criteria before measuring. Record unsupported behavior separately. Refusing every request would eliminate whole classes of failures and produce a useless library.

* **Correctness and security.** The [ledger](../evidence/CVE-TESTS.md) samples 24 published cases. It has no denominator for all existing bugs. We read production source and tests, so describe this as an independent implementation informed by prior work. For each rule, check a valid neighbor, a failure, the next exchange and a deliberately wrong local build. Record proof assumptions, code paths outside the proof and independent review. A historical fix may already be in every current reference. Reproducing it earns no comparative win.
* **Efficiency.** Match the successful work and validation rules. Compare CPU per completed request, allocated bytes, resident memory and tail latency under fixed offered load. Show the raw paired trials and run the correctness checks on the measured artifacts. Keep regressions visible even when another metric improves. [The small-response experiment](../bench/LIBRARY.md) has one outstanding request and cannot establish capacity.
* **Decision.** If comparable builds show no improvement in the chosen metric, record that result. Revisit the design or narrow the claim. A proof can explain why a particular defect cannot occur under explicit assumptions. It cannot measure the rate of unknown defects, the effect of deployment choices or the speed of the shipped program.
