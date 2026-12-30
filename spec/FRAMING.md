[Specification guide](README.md) / **Framing reference**

# How many bytes belong to this message?

Two messages can carry the same headers and end at different places. A request without a declared length or transfer coding ends after the headers. An ordinary response to GET with neither field continues until the connection closes. A client that waits for EOF in both cases can wait forever for a server that is waiting for the next request.

[RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) gives the precedence rules. Our [executable specification](../lean/Policy.lean) takes three inputs. First determine **whose message this is**. Then classify **all transfer codings** and **the declared length**.

## Step 1 · Determine the role

A response inherits context from the oldest unanswered request. Apply the special cases before using the ordinary length table.

| Context | Where HTTP framing ends | Who owns the next byte? |
| --- | --- | --- |
| Validated 101 switch or successful CONNECT | End of the head | The [new protocol or tunnel](HANDOFF.md), including bytes already buffered |
| Other informational response, such as 103 | End of the head | The same request still awaits a final response |
| Response to HEAD, or a 204 or 304 | End of the head | The next outstanding exchange if reuse is allowed |
| Request or other response | Apply the table below | Decided by the selected mode and completion |

Classifying a boundary does not grant permission to switch protocols or accept arbitrary headers. For instance, our ordinary client rejects an unsolicited 101. A successful CONNECT ignores length and transfer coding fields for framing. A 204 sender may not generate a Content-Length. On HEAD and 304, a permitted length describes representation metadata. See [RFC 9110 §8.6](https://www.rfc-editor.org/rfc/rfc9110#section-8.6).

**Why 205 is missing from the third row** is the subject of the [empty response example](DECISIONS.md#can-an-empty-response-still-occupy-five-bytes).

## Step 2 · Classify the fields

**Content-Length.** Validate every digit, even after the count exceeds the body allowance. Leading zeroes do not change the value. Servers and [clients](#the-same-rule-for-responses) refuse lists and repeated lines, including equal lengths. Keep a syntactically valid large number distinct from a malformed one. Only enforce the body allowance when the length actually describes bytes to consume. [Arithmetic, limits and controls](../evidence/LENGTHS.md)

**Transfer-Encoding.** Preserve occurrence order across all field lines. A quoted parameter can contain a comma. The tokenizer has to understand that grammar before it can hand a list to the decision function. The separate `TE` field describes preferences, including willingness to receive trailers. It does not frame the current body.

Consider one field line on an otherwise ordinary request without Content-Length.

```text
Transfer-Encoding: gzip, chunked
```

The last coding is chunked, so the receiver can locate the end. Our servers do not decode gzip and return 501. Write `chunked, gzip` and the receiver cannot use the last coding to delimit a request. It must return 400 and close. This is what the decision function computes.

Now split the first list over two lines.

```text
Transfer-Encoding: gzip
Transfer-Encoding: chunked
```

The RFC reads both as the same list. **Our servers do not. They return 400 for any second line**, [before they look at the codings](#what-about-values-that-almost-parse). That is our own, stricter rule. The table below is for codings on one line.

| Ordered codings | Can the request be delimited? | Current handling |
| --- | --- | --- |
| `chunked` | Yes | Read chunks and trailers. |
| `gzip, chunked` | Yes | Unsupported decoder, 501 and close. |
| `chunked, gzip` | No | 400 and close. |
| `chunked, chunked` | Repeated chunked violates the sender rule | Our receiver rejects and closes. |

[Order and quoting](../evidence/CODINGS.md) · [Kestrel's final-coding test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/MessageBodyTests.cs#L664-L676) · [Direct wire cases](../tests/framing/transfer_checks.py)

## Step 3 · Select a boundary for an ordinary message

Read the first applicable row. These are the project's receiver decisions. A known boundary can still be followed by a decoder, size or policy refusal.

| Fields | Request | Ordinary response |
| --- | --- | --- |
| Invalid framing value or both Transfer-Encoding and Content-Length | Reject and close | Reject and close |
| Valid transfer coding ending in chunked | Through the trailer terminator | Through the trailer terminator |
| Valid transfer coding ending in another coding | Reject and close | Through clean EOF |
| Valid length N and no transfer coding | Exactly N bytes | Exactly N bytes |
| Neither field | Zero bytes | Through clean EOF |

**Where policy enters.** [RFC 9112 §6.1](https://www.rfc-editor.org/rfc/rfc9112#section-6.1) gives a server receiving both fields a choice between rejection and processing according to Transfer-Encoding alone. It must close after responding. We reject the conflict on ordinary messages. This is stricter than resolving the precedence and proceeding.

## Step 4 · Decide whether the connection can continue

A successful length decision is a plan for reading. It does not establish that the bytes arrived. The [body reader](STREAMING.md) can still encounter truncation, a malformed trailer, a limit or a timeout. Clean EOF can complete a close-delimited response, but that connection cannot carry another message.

For a persistent request, [RFC 9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3) requires the server to consume the entire body or close after responding. This applies even when the handler has no interest in the body. [Drain tests](../evidence/DRAIN.md) check that an error cannot be followed by reuse.

## What the 48 combinations cover

Four roles × four transfer categories × three length categories give 48 inputs. They include combinations filtered out by other checks. Agreement on all 48 proves nothing about whether a caller classified the raw message correctly.

The [Rattle implementation](../src/rattle/framing/src/lib.rt) checks the classified cases. The [Lean comparison](../lean/FramingBridge.lean) relates the clauses to the rule and C# lookup. [BloodIR.regroup](../lean/BloodIR.lean) goes further for requests. Given the same ordered classified tokens, even if grouped into different field lines, the three modeled decisions agree. Tokenization, field collection and deciding when to call the function remain separate obligations.

[Read the proof guide](PROOFS.md) · [Inspect the joint experiment](../evidence/BLOOD-IR.md) · [Return to the chapters](README.md#find-a-protocol-rule)

## What about values that almost parse?

Several published bugs came from a server reading a value more generously than its neighbor. The [public test](../tests/library/framing_edges.py) sends each of these to all three servers and requires the same answer, one reply and an empty error body.

| Input | Answer | Why |
|---|---|---|
| `Content-Length: 1 0`, `1<tab>0`, `+5`, `0x5`, `5, 6` | 400, close | Node once read `1 0` as 10 (CVE-2018-7159). Only digits count. |
| `Content-Length: 5,5`, or `Content-Length: 5` on two lines | 400, close | [RFC 9110 §8.6](https://www.rfc-editor.org/rfc/rfc9110#section-8.6) lets a recipient accept equal lengths. nginx and Go refuse any repeat, and so do we. One value has one reader. A single `05` is still 5. |
| `Authorization` or `Proxy-Authorization` twice | 400, close | Two sets of credentials let two readers pick different ones. nginx refuses this too. |
| One such field holding two credentials, as in `Basic YTpi, Basic YTpj` | 400, close | [RFC 9110 §5.3](https://www.rfc-editor.org/rfc/rfc9110#section-5.3) lets a recipient on the way join repeated lines with a comma, so the rule above may never see them. After a comma outside quotes, only a `name=value` parameter may follow. We do not enforce the rest of the [RFC 9110 §11.4](https://www.rfc-editor.org/rfc/rfc9110#section-11.4) grammar, because AWS Signature Version 4 sends values it forbids. |
| A space or tab after `Content-Length: 5` or `Transfer-Encoding: chunked` | Accepted | Optional white space around a value is not part of it (CVE-2019-15606). |
| A vertical tab after `chunked`, a space before the colon, `chunked` together with a length | 400, close | Each lets two servers disagree about the body. |
| A second `Transfer-Encoding` line, whatever it holds | 400, close | Go and nginx take one line. Codings spread over lines are a way to show two servers two framings. |
| A chunk extension in a request, such as `5;a=b`, also when well formed | 400, close | [RFC 9112 §7.1.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1.1) says to ignore an unknown extension. Kestrel skipped them carelessly once (CVE-2025-55315) and now [refuses them all](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1ChunkedEncodingMessageBody.cs#L345-L362) unless a switch is set. No client we know sends one, and we have no old clients to keep working. Our own clients still read them in a response ([EXTENSIONS.md](EXTENSIONS.md)). |
| `Transfer-Encoding: chunked,` or `,chunked`, or an extra empty `Transfer-Encoding:` line | 400, close | [RFC 9110 §5.6.1.2](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.1.2) requires a recipient to ignore a reasonable number of empty list elements. We did until December 2026. Rejecting even one here is a deliberate exception. A neighbor that does not skip them sees an unknown coding and may fall back to the length. [Go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer.go#L634-L646) and [nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L2057-L2059) take only the one word. |
| NUL, a lone CR or any other control byte except a tab, in a field value | 400, close | [RFC 9110 §5.5](https://www.rfc-editor.org/rfc/rfc9110#section-5.5) requires this or a space for CR, LF and NUL. It lets a recipient keep the others in a safe context. We cannot know the context, so we refuse them. |
| A chunk size above the body limit, including one too long for 64 bits | 413, close | A size that wraps to a small number hides the rest of the stream (CVE-2013-2028, CVE-2015-3183). Leading zeros are accepted within the 8 KiB line. |
| A space after a chunk size, or a negative size | 400, close | |
| One empty line (CRLF) before a request line | Skipped | See below. |
| Two or more empty lines, or a bare LF, before a request line | 400, close | See below. |

### The same rule for responses

Our three clients read `Content-Length` and `Transfer-Encoding` in a response as strictly as our servers read them in a request. They used to take the lenient reading. Since December 2026 each of these ends the exchange with an error, and the connection is not used again. All three close it.

| Field lines in a response | Answer |
|---|---|
| `Transfer-Encoding: chunked,` or `,chunked` | Refused |
| Two `Transfer-Encoding` lines, whatever they hold | Refused |
| `Content-Length: 1, 1` | Refused |
| Two `Content-Length` lines, also with equal values such as `1` and `01` | Refused |

[RFC 9110 §5.6.1](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.1.2) says a recipient must skip a few empty list elements, so refusing one is an exception we make on purpose. [RFC 9110 §8.6](https://www.rfc-editor.org/rfc/rfc9110#section-8.6) lets a recipient use one of several equal lengths, or refuse them. Where a value can be read in two ways, two programs on one connection can disagree about where a body ends. We have no old servers to keep working, so we take the strict reading. The cost is that a sloppy but harmless server is refused.

The rule also holds for a reply to HEAD and for a 304, which have no body. A single `01` is still 1, and white space around a value is still not part of it. Our clients still read [chunk extensions](EXTENSIONS.md) in a response. The [client test](../tests/library/client_framing.py) sends every row to all three.

### Why skip exactly one empty line before a request?

[RFC 9112 §2.2](https://www.rfc-editor.org/rfc/rfc9112#section-2.2) says a server SHOULD ignore at least one empty line before a request line, because some clients send a CRLF after a body. Go's own test client does. nginx [skips any number](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_parse.c#L149-L154). We read that code and did not run its tests. Apache once kept every such line in memory without a bound (CVE-2003-0132).

All three servers skip one CRLF and no more. Two empty lines, or a bare LF, get a 400.

We first refused even one, and wrote that the cost was a reconnect. [Replaying Go's tests](../comparison/replay/RESULTS.md) showed a worse cost. The server answered the request, then answered the stray CRLF with a 400 on the same connection. A client that had already sent its next request would read that 400 as its reply. One line is the smallest rule that removes this, and it is still bounded.

### What an error reply contains

A reply to a malformed request has a status line, `Date`, `Connection: close` and `Content-Length: 0`. It has no body and repeats nothing the client sent. The test puts a marker in a bad target, a bad field name, an oversized line, a bad version and an `Expect` value, and requires that it never comes back (CVE-2012-0053, CVE-2007-6203, CVE-2006-3918). Replies written by an application, such as a 404 page, are the application's to get right.

### Repeated fields we still accept

nginx also refuses a repeated `If-Match`, `If-None-Match`, `If-Modified-Since`, `If-Unmodified-Since`, `If-Range` and `Content-Range`. We do not. `If-Match` and `If-None-Match` are lists, and [RFC 9110 §5.3](https://www.rfc-editor.org/rfc/rfc9110#section-5.3) lets a list arrive on several lines. For the date conditions, our rule is the RFC's: an invalid condition is ignored and the request is served without it. That fails toward sending the full reply, which is safe.

[framing.vigil](../vigil/models/framing.vigil) writes two requests with bodies on one connection, cuts the bytes at each of 112 places and holds the run to six invariants. [C#, Blood, Rattle and C17 were sent every cut](../tests/framing/marks/README.md), and `vigil judge` accepts the marks of each.
