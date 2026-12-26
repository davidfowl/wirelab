[Replay](README.md) / What the runs showed

# Replaying other servers' own tests

We took the raw requests from the public tests of Go's `net/http`, nginx, Kestrel, llhttp (the parser inside Node) and h11 at the pinned commits and sent the same bytes to our three public servers. **None of the upstream servers or test suites was run.** The expected answers come from reading their tests.

| Suite | Cases | Agree | Differ | Not comparable | Same answer from C#, Blood and Rattle |
|---|---:|---:|---:|---:|---|
| [Go](go/cases.json) | 202 | 148 | 43 | 11 | 202 of 202 |
| [nginx-tests](nginx/cases.json) | 383 | 263 | 114 | 6 | 383 of 383 |
| [Kestrel](kestrel/README.md) | 729 | 525 | 204 | 0 | 721 of 729 |
| [llhttp](llhttp/cases.json) | 262 | 146 | 40 | 76 | 258 of 262 |
| [h11](h11/cases.json) | 63 | 53 | 8 | 2 | 63 of 63 |

Per-case tables are in `results/` in each folder. All five suites ran on 26 December 2026 against `main` at ac23358. C# and Blood were the ordinary builds. **Rattle was a rustc build, not the native one.**

This is the fifth run for Go and nginx. No answer in it changed from the fourth, which came after all four gaps below were fixed and chunk extensions were refused. The third run had 149 and 259 in agreement. The first run had 149 and 193 in agreement, the second 148 and 200.

**Our three servers gave the same status and the same close on 1,627 of the 1,639 requests.** The [other 12](#where-our-servers-differ) are heads that never end.

No difference is a framing hole. Where the two lengths of a request disagree, or the framing is unclear, ours refuse and close.

## Go and nginx

### Differences that are gaps

The first run found three and the third run one more. All four are fixed.

| What | Cases in the first run | Issue |
|---|---:|---|
| **Fixed.** Every HTTP/1.0 request got 400. Go, nginx and Kestrel serve them. All three servers now [serve one request and close](../../spec/START-LINES.md#http10-clients). | 82 nginx, 5 Go | [#106](https://github.com/davidfowl/wirelab/issues/106) |
| A `Host` with empty labels, such as `.` or `..example.com`, was served. nginx refuses it. This was hidden while HTTP/1.0 was refused. Now refused, and a leading dot too, which nginx accepts. | 8 nginx, 4 of them with CRLF | [#107](https://github.com/davidfowl/wirelab/issues/107) |
| **Fixed.** A CRLF after a request body got its own 400, which a client could take for its next reply. Go's test client sends one. All three servers now skip exactly one. | 2 Go | [#105](https://github.com/davidfowl/wirelab/issues/105) |
| **Fixed for the fields that decide framing and identity.** A repeated `Content-Length` with equal values was accepted, and so was a repeated `Authorization`. All three servers now refuse both. | 6 nginx, 1 Go | [#104](https://github.com/davidfowl/wirelab/issues/104) |

### Differences we keep, and why

| What | Cases | Why |
|---|---:|---|
| Bare LF line endings get 400. nginx accepts them, and its test helpers send them. | 59 nginx | [CRLF only](../../evidence/LINES.md). Two servers that disagree about a bare LF can disagree about where a request ends. |
| `Transfer-Encoding` that does not end in `chunked` gets 400. Go and nginx answer 501. | 11 Go, 2 nginx | [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) says the server MUST answer 400 and close. |
| The same `Content-Length` on two lines gets 400. nginx refuses it too. Go accepts it, though Go refuses `5,5` in one field. | 4 Go | The two references disagree. We take the stricter answer in both forms. |
| A repeated `If-Match`, `If-None-Match`, `If-Modified-Since`, `If-Unmodified-Since`, `If-Range` or `Content-Range` is accepted. nginx refuses each. | 16 nginx | The first two are lists, which may span lines. For the rest an invalid condition is ignored, as the RFC says. See [spec/FRAMING.md](../../spec/FRAMING.md#repeated-fields-we-still-accept). |
| HTTP/1.0 keep-alive is not offered, and the status line says `HTTP/1.1`. Go keeps the connection and answers `HTTP/1.0`. | 4 Go | One request and a close is the smallest correct service. The RFC allows the higher version in the reply. |
| An HTTP/1.0 request with `Transfer-Encoding` gets 400. Go accepts it. | 4 Go | [RFC 9112 §6.1](https://www.rfc-editor.org/rfc/rfc9112#section-6.1) says to treat the framing as faulty. |
| A `#` in a request target gets 400. nginx drops the fragment and serves it. | 8 nginx | A fragment is never sent to a server. |
| `Transfer-Encoding` together with `Content-Length` gets 400. Go accepts it and drops the length. | 6 Go | The RFC allows either. This is the classic smuggling input. |
| No `Host` on an HTTP/1.1 request, an unbracketed IPv6 `Host`, or one with a zone gets 400. Go accepts them. | 4 Go | [RFC 9112 §3.2](https://www.rfc-editor.org/rfc/rfc9112#section-3.2) requires a valid `Host`. |
| A chunk extension in a request gets 400. Go skips it. | 1 Go | Kestrel refuses every extension by default since its smuggling fix, and we have no old clients to keep working. See [the framing rules](../../spec/FRAMING.md#what-about-values-that-almost-parse). |
| An empty `Host` value gets 400. Go accepts it. | 1 Go | Stricter than the grammar, which allows an empty host. No client we know of sends one. |
| A length too long to count gets 413. Go answers 400. | 2 Go | We treat it as a size, as we do for chunk sizes. |
| A header line of 2 MiB gets 400. Go answers 431. | 1 Go | 431 would say more. Not changed. |
| A chunk size with leading zeros beyond 16 digits is accepted. Go refuses it. | 1 Go | The value is small and the line is bounded at 8 KiB. |
| Raw UTF-8 bytes in a target get 400. nginx's control listener accepts them. | 1 nginx | A target is visible ASCII. A client must percent-encode. |

### Differences that come from the test, not the server

| What | Cases |
|---|---:|
| nginx's test sets a small body limit, or relies on a directive. Ours has other limits. | 8 nginx |
| Go's handler answers without reading the body. Our example reads it first, so it waits for a body the test never sends, or reads the next request as the body the client promised. | 6 Go |
| The answer comes from the application: `OPTIONS *`, `TRACE` and `CONNECT` reach our example and get 404 or 501. | 3 nginx, 1 Go |
| nginx's control listener has its own parser, which accepts fewer versions. | 3 nginx |
| We skip 100 Continue when the body arrived with the head, which the RFC allows. | 2 nginx |

The counts in the last two tables above were made by reading the result files, not by a script, and may be off by one or two.

## Kestrel, llhttp and h11

These counts are made by a script. Each suite's `reasons.json` names every differing case under one reason, and `summary.py --reasons` fails if one is missing or named twice. A case that fits several reasons is counted under the first that decides it.

Kestrel's tests run with settings that are not Kestrel's defaults. 58 cases depend on one, and each [says which](kestrel/README.md#kestrels-tests-do-not-run-with-kestrels-defaults). 51 llhttp cases turn on a lenient mode, named in the case. Node leaves those modes off by default.

### Gaps: 7 cases

| What | Cases | Why |
|---|---:|---|
| A percent-encoded NUL (`%00`) in the path is accepted. | 7 kestrel | Open: [#229](https://github.com/davidfowl/wirelab/issues/229). [RFC 3986 §7.3](https://www.rfc-editor.org/rfc/rfc3986#section-7.3) suggests refusing it. |

### Where our servers differ

12 cases. All of them stop inside the head and keep the connection open. We ran them three times, once with a wait of nine seconds.

| What | Cases | Why |
|---|---:|---|
| Rattle sends nothing when a bad target or `Content-Length` arrives and the head never ends. C# and Blood refuse at once. | 8 kestrel, 4 llhttp | Open: [#230](https://github.com/davidfowl/wirelab/issues/230). We sent the ten distinct lines again with the head completed, and all three gave the same answer. |

### Differences we keep: 231 cases

| What | Cases | Why |
|---|---:|---|
| An empty `Host` value gets 400. | 55 kestrel | The grammar allows it. Ours is stricter. No client we know of sends one for an `http` URL, whose host may not be empty ([RFC 9110 §4.2.1](https://www.rfc-editor.org/rfc/rfc9110#section-4.2.1)). Kestrel's tests send one in most requests, so each such case has a copy with `Host: localhost`. |
| `Host: .` gets 400. | 1 kestrel | An empty label. [Not supported](../../spec/NOT-SUPPORTED.md#allowed-by-the-rfc-refused-here). |
| A `Host` line run together with the next field (`www.foo.comConnection: keep-alive`) gets 400. | 1 kestrel | A space cannot appear in a host. The test turns on `AllowHostHeaderOverride`. |
| A line that ends in a bare LF gets 400. | 34 kestrel, 2 llhttp | [Not supported](../../spec/NOT-SUPPORTED.md#allowed-by-the-rfc-refused-here). |
| A chunk extension in a request gets 400. | 10 kestrel, 1 h11 | [Not supported](../../spec/NOT-SUPPORTED.md#allowed-by-the-rfc-refused-here). Kestrel's default is the same. Its tests turn on `EnableChunkedExtensions`. |
| An HTTP/1.0 request with `Transfer-Encoding` gets 400. | 2 kestrel | [The framing is faulty](../../spec/START-LINES.md#http10-clients). |
| `Transfer-Encoding` together with `Content-Length` gets 400. | 1 kestrel | [Not supported](../../spec/NOT-SUPPORTED.md#allowed-by-the-rfc-refused-here). |
| A trailer section with `Trailer` or `Content-Type` in it gets 400. | 1 kestrel, 1 llhttp | [These names are not allowed in trailers](../../spec/TRAILERS.md). |
| More than one empty line, a bare CR or a bare LF between requests gets 400. | 14 kestrel, 1 llhttp | [Not supported](../../spec/NOT-SUPPORTED.md#allowed-by-the-rfc-refused-here). One CRLF is skipped. |
| HTTP/1.0 keep-alive is not offered. | 3 kestrel | [One reply and a close](../../spec/START-LINES.md#http10-clients). |
| An HTTP/1.0 POST or PUT without a length is served with an empty body. | 2 kestrel | [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) gives a request without either field a length of zero. |
| A `Host` that differs from an absolute-form target is ignored and the request is served. | 4 kestrel | [The target decides](../../spec/TARGETS.md), as [RFC 9112 §3.2.2](https://www.rfc-editor.org/rfc/rfc9112#section-3.2.2) requires. |
| `Host: a=b`, and `%20` in the host of a target, are accepted. | 4 kestrel | [RFC 3986 §3.2.2](https://www.rfc-editor.org/rfc/rfc3986#section-3.2.2) allows both in a registered name ([our profile](../../spec/TARGETS.md#implementation-profile)). |
| A user name in an absolute-form target gets 400. | 7 kestrel, 1 llhttp | [Excluded](../../spec/TARGETS.md#implementation-profile). [RFC 9110 §4.2.4](https://www.rfc-editor.org/rfc/rfc9110#section-4.2.4) says to treat it as an error. |
| A `%` that does not start two hex digits gets 400. | 2 kestrel | [Percent triples are checked](../../spec/TARGETS.md#implementation-profile). |
| A `#`, a double quote or a vertical bar in a target gets 400. | 2 kestrel, 3 llhttp | None of them is a [URI character in a path or query](../../spec/TARGETS.md#implementation-profile). The Kestrel tests turn on `AllowFragmentInRequestTarget`. |
| More than one space between the parts of a request line gets 400. | 2 kestrel | [One space at each separator](../../spec/START-LINES.md#where-do-the-two-spaces-go). |
| HTTP/1.2 is served as HTTP/1.1. Kestrel answers 505. | 1 kestrel | [A higher minor version is read as 1.1](../../spec/START-LINES.md#contract-for-direct-endpoints). |
| A malformed version such as `http/1.1` gets 400. Kestrel answers 505. | 6 kestrel | [505 is for a well-formed version with another major number](../../spec/START-LINES.md#contract-for-direct-endpoints). |
| `*` or a bare authority with the wrong method gets 400. Kestrel answers 405. | 22 kestrel, 1 llhttp | The request line is invalid ([RFC 9112 §3](https://www.rfc-editor.org/rfc/rfc9112#section-3)). 405 is about a resource that exists ([spec](../../spec/METHODS.md)). |
| A field value with a byte above 0x7F that is not UTF-8 is accepted. | 3 kestrel | [RFC 9110 §5.5](https://www.rfc-editor.org/rfc/rfc9110#section-5.5) allows these bytes and says to treat them as opaque ([line rule](../../evidence/LINES.md)). |
| A client that half-closes inside a head or a chunk gets 400. Kestrel sends nothing. | 5 kestrel | The client may still be reading, so we answer before closing. |
| `CONNECT` with no port, or on HTTP/1.0, gets 400. | 1 kestrel, 4 llhttp | [RFC 9110 §9.3.6](https://www.rfc-editor.org/rfc/rfc9110#section-9.3.6) requires a port. [HTTP/1.0 clients get no tunnel](../../spec/START-LINES.md#http10-clients). |
| White space after a chunk size gets 400. | 1 llhttp, 1 h11 | [Refused](../../spec/FRAMING.md#what-about-values-that-almost-parse). |
| `deflate, chunked`, or the two on separate lines, is refused. | 2 llhttp | [Not supported](../../spec/NOT-SUPPORTED.md#allowed-by-the-rfc-refused-here). These two inputs also have a `#` in the target. |
| A request line with no version (HTTP/0.9), or with RTSP or ICE as the protocol, gets 400. | 4 llhttp | [The line needs `HTTP/` and two digits](../../spec/START-LINES.md#contract-for-direct-endpoints). |
| HTTP/5.6 gets 505. | 1 llhttp | The test turns on llhttp's version leniency. [Another major number is refused](../../spec/START-LINES.md#contract-for-direct-endpoints). |
| A control character in a field value gets 400. | 4 llhttp, 1 h11 | [Not supported](../../spec/NOT-SUPPORTED.md#allowed-by-the-rfc-refused-here). |
| A folded field line gets 400. | 5 llhttp, 1 h11 | [Not supported](../../spec/NOT-SUPPORTED.md#allowed-by-the-rfc-refused-here). |
| A space before the colon, or a CR without LF, gets 400. | 5 llhttp | [RFC 9112 §5.1](https://www.rfc-editor.org/rfc/rfc9112#section-5.1) requires it for the colon. Each of these tests turns on a lenient mode of llhttp. |
| A `Connection` value with a space inside a member (`close foo`) gets 400. | 4 llhttp | It is not a [list of tokens](../../spec/SECTIONS.md). |
| `ANNOUNCE` on HTTP/1.0 is an unknown method and gets 404 from the application. | 1 llhttp | llhttp keeps a list of methods for each protocol. [An unknown method is a routing question](../../spec/METHODS.md). |
| A transfer coding that does not end in `chunked` gets 400, not 501. | 2 h11 | [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) says the server MUST answer 400. [Not supported](../../spec/NOT-SUPPORTED.md#allowed-by-the-rfc-refused-here). |
| The same `Content-Length` twice, or as a list, gets 400. | 2 h11 | [Not supported](../../spec/NOT-SUPPORTED.md#allowed-by-the-rfc-refused-here). |

### Differences that come from the test: 14 cases

| What | Cases | Why |
|---|---:|---|
| `CONNECT` gets 501. | 4 kestrel | Our example offers no tunnel. |
| The test sends a request line, or the start of a chunk size, and no more. Kestrel answers at the first bad byte. Ours answer when the line or the head is complete. | 9 kestrel | Eight are request lines, and each has a copy with the head completed. |
| The HTTP/2 preface gets 505. Kestrel answers with an HTTP/2 GOAWAY frame. | 1 kestrel | We do not speak HTTP/2. |

### Pending

- 15 Kestrel cases have an `https://` target. We serve the well-formed ones today. [#135](https://github.com/davidfowl/wirelab/issues/135) plans 421 for them on a cleartext listener, so their verdicts will change.
- [#136](https://github.com/davidfowl/wirelab/issues/136) is about 426 replies. No case here depends on it.
- An over-long request line now gets [414 or 501](https://github.com/davidfowl/wirelab/issues/133). No case in the five suites sends one, because Kestrel's tests set their own limits.

## What this run cannot show

- The expected answers were read from test source. A misreading of a Perl helper or a Go table would not be caught.
- 69 Go cases and 172 nginx cases are adapted: retargeted to `/` or `/echo`, given a `Host`, or converted to CRLF. The case files mark each one.
- 345 Kestrel cases, 98 llhttp cases and 31 h11 cases are adapted. Most were given a `Host`, or were a single line and had to be completed to a request.
- llhttp and h11 are parsers. Their tests show accepted or refused, not a reply. Where llhttp's input has no `Host`, an accept cannot be compared, and most of the 76 not comparable cases are these.
- When a server sends nothing, the runner counts the request as refused. A case that never ends can agree for that reason.
- Native Rattle was not run on this revision.
- Our example applications are small. A case that needs a handler to act in a certain way is not comparable.
- nginx's `closes` is inferred on most cases, because its helper reads until the server closes.
