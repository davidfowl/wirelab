# Version and status decisions

## What the comparisons taught us

| Pinned source | Observation | Question for our specification |
|---|---|---|
| [Kestrel request test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/HttpParserTests.cs#L640-L649) | Expects 505 for HTTP/1.2 | Does a new minor number require a different protocol? |
| [nginx request parser](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_parse.c#L749-L822) | Checks the major number and accumulates additional minor digits | Can a valid numeric value have an invalid spelling? |
| [Go response tests](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/response_test.go#L1057-L1087) | Accept HTTP/1.2 and HTTP/2.0 in the line reader, plus 000 and 999 | What can an application treat as a valid HTTP response? |
| [Apache httpd request protocol](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/server/protocol.c#L1140-L1164) | Distinguishes exact casing and a compatibility path governed by strictness | Is casing part of the grammar? |
| [llhttp version gate](https://github.com/nodejs/llhttp/blob/485eb19ecd469c37e40e3d5ae444415c7c4b2eae/src/llhttp/http.ts#L307-L327) | Checks a finite list unless version leniency is selected | Does validation stop at digit syntax? |
| [Node HTTP server](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/internal/http/server.js#L1600-L1625) | The Host check and request counter here are inside a version-specific branch | Does every accepted minor get the same admission checks? |

These are different interfaces. A parser test alone cannot establish how an entire server or client treats a message. No vulnerability finding follows from the comparison.

## Contract for direct endpoints

* [RFC 9112 §2.3](https://www.rfc-editor.org/rfc/rfc9112#section-2.3) gives a case-sensitive HTTP/ prefix and two single ASCII digits separated by a dot. The strict profile requires a single SP at each separator. A malformed version on an otherwise conventional request yields 400.
* [RFC 9110 §6.2](https://www.rfc-editor.org/rfc/rfc9110#section-6.2) recommends receiving higher minor versions under the highest implemented minor within the same major. We receive 1.1 through 1.9 under HTTP/1.1 semantics and emit only 1.1. The version table still refuses 1.0. There are two exceptions: requests from [HTTP/1.0 clients](#http10-clients) and [HTTP/1.0 replies](#http10-replies). A different major on an HTTP-shaped request line gets [505](https://www.rfc-editor.org/rfc/rfc9110#section-15.6.6), an explanation and connection close. HEAD omits the body and keeps the corresponding length. This rule does not implement other protocols or their prefaces. Clients fail closed for versions outside the supported range.
* [RFC 9112 §4](https://www.rfc-editor.org/rfc/rfc9112#section-4) permits an empty reason phrase. We require the separating SP even then. The reason conveys no framing information. [RFC 9110 §15](https://www.rfc-editor.org/rfc/rfc9110#section-15) defines 100 through 599 and class semantics. The direct pipeline preserves unknown final codes and waits through informational responses. 101 requires a negotiated switch. For out-of-range codes the conformance clients abort and report a protocol error to avoid presenting an invented status. This is a deliberate departure from the SHOULD to process the response like a 5xx. A general client still needs explicit error-class and cache policy.

## Where do the two spaces go?

A persistent connection can deliver this whole input in one read or split it anywhere. The first target includes a query, and the next request must survive parsing the first.

```text
GET /a?b HTTP/1.1\r\nHost: example.org\r\n\r\nHEAD / HTTP/1.1\r\n...
   ^    ^
   3    8    (zero-based offsets in the first line)
```

[RFC 9112 §3](https://www.rfc-editor.org/rfc/rfc9112#section-3) gives a grammar with single spaces. It also permits recipients to use more lenient whitespace parsing. This project chooses the grammar. A second adjacent space cannot stand for an empty target. A tab cannot separate the words. A trailing space is extra input, even if a human would ignore it.

| Reader | How it separates the words | What stops a third space? |
| --- | --- | --- |
| [Blood](../src/blood/request.blood) | Scan method token bytes, require SP, then scan the visible target up to SP | The version predicate consumes the entire remaining slice |
| [Rattle](../src/rattle/src/message.rs) | Split at most twice with `splitn(3)` | Exact version syntax on the unsplit suffix |
| [.NET 11](../src/csharp/Server.cs) | Search for SP twice and return the two offsets | The splitter explicitly rejects SP in the suffix. Version syntax also rejects it |

The [independent grammar](../lean/RequestLineSplit.lean) describes a concatenation of three nonempty, space-free sequences with two literal spaces. Lean proves the search algorithm accepts exactly those decompositions, round trips all such triples and has a unique result. A tab *inside* one of these sequences still needs the separate method, target or version check.

### How could the wire tests miss a changed splitter?

We changed the last .NET check from “does the version contain a space?” to “does it contain a tab?” The splitter now accepts `GET / HTTP/1.1 extra`. The version reader rejects it later. The public tests stayed green. [Lean rejected the changed operand](../lean/RequestLineIL.lean). Changing the second search to look for a tab also broke a valid GET, which both checks detected. This distinguishes failure of an internal contract from an observed protocol failure.

[The extractor](../verification/request_line.py) recognizes one 97-byte Release CIL instruction sequence in each of the public library and direct fixture. It resolves the calls, checks branch offsets, checks how the caller slices the original line, and exports three byte constants. Lean proves agreement with the grammar for the recognized model and bounds on the resulting slices. It assumes the extractor, runtime span operations and ordinary integer arithmetic within the 8 KiB limit. It does not prove the remainder of the parser, the pool lifetime or either other compiled implementation.

The [public .NET regression](../tests/library/csharp/RequestLineChecks.cs) inspects the first request after processing its successor and disposing the connection. The [portable profile](../conformance#run-just-the-public-servers) exercises 237 line splits on each server. TCP may coalesce writes. The .NET test also supplies one byte per read.

```sh
dotnet build verification/inspect -c Release
dotnet build src/csharp -c Release
dotnet build tests/library/csharp -c Release
python evidence/check-request-line.py
```

## Evidence boundary

[StartLine](../lean/StartLine.lean) defines version decisions and proves an equivalence for a status prefix with an arbitrary suffix. The independent encoder splits the number by division and remainder. The decoder uses place values. [StartLineIL](../lean/StartLineIL.lean) evaluates two extracted .NET 11 Release methods under restricted stack semantics. It checks the version decision for every pair of digits and substitutes the compiled digit arithmetic into the Lean reader. Try changing the hundreds multiplier to ten or making 1.2 fail. [The proof script](../verification/prove.sh) builds those changes in a temporary copy.

The actual caller's character checks, suffix validation, exception handling and network effects remain outside those two theorems. AnTT checks the version policy on natural numbers independently. Blood and the Rattle dialect consume generated decisions. Native implementation verification remains open.

Run from the project directory with the direct binaries built and the environment loaded.

```sh
python -m tests.server.version_checks
bash verification/prove.sh
bash evidence/check-antt.sh
```

[The loopback test](../tests/server/version_checks.py) enumerates all 100 version pairs per server, malformed spellings, HEAD suppression and reuse with a 1.1 successor. For every accepted minor it withholds the payload until 100, checks that missing Host is refused before any invitation, and checks the boundary after the echo. For each client it sends 99 informational codes and all 400 final codes, alternating empty and opaque reasons, plus 19 refusal cases. [Handoff checks](../tests/streaming/handoff_checks.py) exercise 101 separately. TCP write boundaries do not establish every possible segmentation.

Recorded results include [loopback](../evidence/start-lines.log), [compiled Lean checks](../evidence/start-proof.log), [standalone AnTT](../evidence/start-antt.log) and [handoff tests](../evidence/handoff.log). Rattle network observations use the compatibility build.

## HTTP/1.0 replies

Our clients first refused every HTTP/1.0 reply. Then we tried [real forward proxies](../comparison/forward_proxies). Apache httpd and Tinyproxy answer a successful CONNECT with `HTTP/1.0 200`, so none of our clients could open a tunnel through them ([#398](https://github.com/davidfowl/wirelab/issues/398)). They now accept a status line that begins with exactly `HTTP/1.0`.

| Rule | Why |
|---|---|
| The connection closes after the reply, also if it says `keep-alive`. | [RFC 9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3) lets a client stay if it says so. We do not offer that. [Go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer.go#L788-L804) does. |
| A `2xx` to CONNECT opens the tunnel. The version alone does not count as `Connection: close`. | A tunnel has no next request. A real [close on a tunnel](CONNECT.md#why-did-every-client-refuse-a-working-tunnel) is still refused by default. |
| `Transfer-Encoding` is refused. | [RFC 9112 §6.1](https://www.rfc-editor.org/rfc/rfc9112#section-6.1): the framing is faulty. |
| A 1xx is refused, 101 included. | [HTTP/1.0 has none](https://www.rfc-editor.org/rfc/rfc9110#section-15.2). |

The tests cover [ordinary replies](../tests/library/client_shared.py), [the close](../tests/library/client_hold.py), [handshakes](../tests/library/client_handshake.py) and [the pool](../tests/library/client_pool.py). [Altered clients](../evidence/check-client-reuse.py) break each rule in each language and fail them. The Lean proof still covers the version table. It does not cover this exception.

## What if the request line is too long?

A request line may hold 8,192 bytes. The answer to a longer one depends on the bytes before the limit. Every answer closes the connection and has an empty body.

| Before the limit | Answer |
|---|---|
| A method, a space and a target that looks right so far | 414. The limit may also fall inside the version. |
| Only method bytes | 501 |
| Anything already malformed: no method, a byte a target cannot hold, a second space with no version after it | 400 |

RFC 9112 §3 asks for 414 when the target is too long and for 501 when the method is. nginx sends [414](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L1255-L1262) for any over-long line and so does [Kestrel](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1Connection.cs#L36-L37). Go sends [431](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L2176-L2182) for any over-long head. We read those and did not run them. All three of our servers sent 400 until the [RFC audit](https://github.com/davidfowl/wirelab/issues/126) found it ([#133](https://github.com/davidfowl/wirelab/issues/133)). The [public test](../tests/library/framing_edges.py) pins the limit from both sides, one byte at a time across the version.

## HTTP/1.0 clients

We first refused every HTTP/1.0 request, as a scope choice. [Replaying nginx's and Go's tests](../comparison/replay/RESULTS.md) showed what that costs: nginx's own test helpers speak HTTP/1.0, as do ApacheBench and plain health checks, and Go, nginx and Kestrel all serve them. So the servers now accept a request line that ends in exactly `HTTP/1.0`, and give that client only what it can read ([RFC 9112 Appendix C](https://www.rfc-editor.org/rfc/rfc9112#appendix-C)).

| Rule | Why |
|---|---|
| `Host` may be absent. The authority is then empty. | HTTP/1.0 did not require it. |
| One reply, with `Connection: close`, then the server closes. A second request in the same write is not served. | We do not offer HTTP/1.0 keep-alive. |
| No 100 Continue, and `Expect` is ignored. | [RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1) |
| `Upgrade` and `TE` are ignored. `CONNECT` gets 400. | [RFC 9110 §7.8](https://www.rfc-editor.org/rfc/rfc9110#section-7.8) |
| A request with `Transfer-Encoding` gets 400. | [RFC 9112 §6.1](https://www.rfc-editor.org/rfc/rfc9112#section-6.1): the framing is faulty. |
| The reply is never chunked and has no trailers. A reply of unknown length ends when the server closes. Early Hints are dropped. | The client cannot read a transfer coding or an interim reply. |

The status line still says `HTTP/1.1`, which the RFC allows. The [framing test](../tests/library/framing_edges.py) checks the request rules on all three servers, and [legacy.py](../tests/library/legacy.py) checks a streamed reply.

**How Blood carries the flag.** Blood's reply path has to know the client's version. Its shared request record cannot grow, because a proof pins compiled client code that builds it. An unused last field was enough to fail that proof. So the server's own loop marks an HTTP/1.0 request in the expectation state, which such a request never uses, and the reply path takes the chunk framing back out of the encoded head. [#108](https://github.com/davidfowl/wirelab/issues/108) has the history.

The three differ in one small way. Blood's handler does not see the `Expect`, `Upgrade` and `TE` fields of an HTTP/1.0 request, because Blood drops them before parsing. C# and Rattle show them to the handler and ignore them themselves.
