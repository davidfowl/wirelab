[Replay](README.md) / What the runs showed

# Replaying Go's and nginx's own tests

We took the raw requests from Go's `net/http` tests and from nginx-tests at the pinned commits and sent the same bytes to our three public servers. Go and nginx themselves were not run. Their expected answers come from reading their tests.

| Suite | Cases | Agree | Differ | Not comparable | Same answer from C#, Blood and Rattle |
|---|---:|---:|---:|---:|---|
| [Go](go/cases.json) | 202 | 148 | 43 | 11 | 202 of 202 |
| [nginx-tests](nginx/cases.json) | 383 | 263 | 114 | 6 | 383 of 383 |

Per-case tables are in `go/results/` and `nginx/results/`. These numbers are from the fourth run on 25 December 2026, after all four gaps below were fixed and chunk extensions were refused. The third run had 149 and 259 in agreement. The first run had 149 and 193 in agreement, the second 148 and 200.

**Our three servers gave the same status and the same close on all 585 requests.**

No difference is a framing hole. Where the two lengths of a request disagree, or the framing is unclear, ours refuse and close.

## Differences that are gaps

The first run found three and the third run one more. All four are fixed.

| What | Cases in the first run | Issue |
|---|---:|---|
| **Fixed.** Every HTTP/1.0 request got 400. Go, nginx and Kestrel serve them. All three servers now [serve one request and close](../../spec/START-LINES.md#http10-clients). | 82 nginx, 5 Go | [#106](https://github.com/davidfowl/wirelab/issues/106) |
| A `Host` with empty labels, such as `.` or `..example.com`, was served. nginx refuses it. This was hidden while HTTP/1.0 was refused. Now refused, and a leading dot too, which nginx accepts. | 8 nginx, 4 of them with CRLF | [#107](https://github.com/davidfowl/wirelab/issues/107) |
| **Fixed.** A CRLF after a request body got its own 400, which a client could take for its next reply. Go's test client sends one. All three servers now skip exactly one. | 2 Go | [#105](https://github.com/davidfowl/wirelab/issues/105) |
| **Fixed for the fields that decide framing and identity.** A repeated `Content-Length` with equal values was accepted, and so was a repeated `Authorization`. All three servers now refuse both. | 6 nginx, 1 Go | [#104](https://github.com/davidfowl/wirelab/issues/104) |

## Differences we keep, and why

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

## Differences that come from the test, not the server

| What | Cases |
|---|---:|
| nginx's test sets a small body limit, or relies on a directive. Ours has other limits. | 8 nginx |
| Go's handler answers without reading the body. Our example reads it first, so it waits for a body the test never sends, or reads the next request as the body the client promised. | 6 Go |
| The answer comes from the application: `OPTIONS *`, `TRACE` and `CONNECT` reach our example and get 404 or 501. | 3 nginx, 1 Go |
| nginx's control listener has its own parser, which accepts fewer versions. | 3 nginx |
| We skip 100 Continue when the body arrived with the head, which the RFC allows. | 2 nginx |

The counts in the last two tables were made by reading the result files, not by a script, and may be off by one or two.

## What this run cannot show

- The expected answers were read from test source. A misreading of a Perl helper or a Go table would not be caught.
- 69 Go cases and 172 nginx cases are adapted: retargeted to `/` or `/echo`, given a `Host`, or converted to CRLF. The case files mark each one.
- Our example applications are small. A case that needs a handler to act in a certain way is not comparable.
- nginx's `closes` is inferred on most cases, because its helper reads until the server closes.
