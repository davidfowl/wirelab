# How we specify HTTP/1.1

**Where does one message end and the next one begin?**

Imagine a server reading two requests from the same TCP connection. The first asks it to echo three bytes. The second asks for the home page. The server echoes the right three bytes, but the next request fails.

What could a test that checks only the echo have missed?

For a client example, see [what 3,805 handoff schedules missed](CONNECT.md). A proxy and a tunnel destination can have different addresses. The existing checks made them indistinguishable.

[1 · Follow the bytes](#follow-the-bytes) &nbsp; / &nbsp; [2 · Resolve ambiguity](DECISIONS.md) &nbsp; / &nbsp; [3 · Read a proof](PROOFS.md) &nbsp; / &nbsp; [4 · Compare servers](../comparison/boundary)

**Building another server or client?** Use the [portable kit](../conformance) to run this example against your own program. The kit separates shared rules from application choices, includes the proofs and shows where a new implementation must supply evidence.

## Follow the bytes

TCP delivers an ordered stream. One read can contain half a line, a complete message or the end of one request and the start of another. **Framing** is the rule that assigns each byte to the right message.

Here is the first request and the beginning of the second. Each `\r\n` represents two bytes, carriage return and line feed. The visual line breaks add nothing.

```text
POST /echo HTTP/1.1\r\n
Host: example.org\r\n
Transfer-Encoding: chunked\r\n
\r\n
3\r\n
a\r\n\r\n
0\r\n
X-Note:end\r\n
\r\n
GET / HTTP/1.1\r\n
…
```

The first blank line ends the **head**, which contains the request line and headers. The header `Transfer-Encoding: chunked` tells the reader to expect a sequence of sized blocks. A chunk starts with its size in hexadecimal.

![The chunk size occupies offsets 0–2, payload 3–5, delimiter 6–7, last chunk 8–10, trailer 11–22 and blank line 23–24.](images/chunk-boundary.svg)

1. **Count three bytes.** The payload is `a\r\n`. Its last two bytes happen to look like a delimiter. They belong to the application.
2. **Consume another CRLF.** The next two bytes are framing. They never reach the echo handler.
3. **Read the zero chunk.** There is no more payload. A trailer field, `X-Note:end`, still follows.
4. **Wait for the final blank line.** Only now is the message complete. Leave the `G` of `GET` untouched for the next request.

A reader that finishes at the zero chunk can echo the correct payload and then try to parse `X-Note:end` as a request line. **The unread bytes are part of the result.**

## Turn the example into a rule

[HTTP/1.1 chunked coding](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) gives us the grammar. We write down what a caller must be able to observe. For this example, count from the first chunk size.

| Input so far | What the receiver knows | What it can do |
| --- | --- | --- |
| Through byte 5 | All three payload bytes arrived | A streaming consumer can see them. Completion is still pending. |
| Through byte 10 | The zero chunk arrived | Start reading trailers. |
| Through byte 23 | The final CR arrived | Wait for LF. An end of stream here means failure. |
| Through byte 24 | The trailer section is complete | Return the payload and trailer separately. Leave any following bytes unread. |

This gives us a general property to check. For any valid message in the modeled grammar and any following bytes, decoding the encoded message must recover the original content, the ordered trailers and **exactly** those following bytes. Dividing the same stream into different reads must preserve the result, assuming the same deadlines and transport outcome.

### Try it on a real server

From the repository root with the [pinned .NET 11 SDK](../global.json) and Python installed, run

```sh
dotnet build examples/csharp -c Release
python -m tests.library.boundaries csharp
```

The [test](../tests/library/boundaries.py) starts the example on loopback. It divides the 25 bytes above at each of 26 positions, appends a complete GET, and checks **both** responses. It then ends the stream at each of the 25 incomplete positions. The buffered server must return one 400 and close. TCP may combine the two writes.

After [building all three examples](../tests/library), omit `csharp` to run the same experiment against C#, Blood and native Rattle. The [streaming fixtures](STREAMING.md) have a different obligation. Once they have started a response, a late failure can force them to abort it.

### Try the same request on C17

On Linux, run the unchanged [boundary test](../tests/library/boundaries.py)
against the [standalone C handler](../src/c/handlers/echo.c) on a temporary port.

```sh
src/c/build.sh app
python3 - <<'PY'
from tests.library import boundaries
from tests.library.outcomes import free_port

boundaries.EXAMPLES["c"] = (["src/c/bin/example"], free_port())
boundaries.check("c")
PY
```

The C example passed six trailer controls. All 26 splits preserved the
payload and the following GET. All 25 incomplete prefixes returned 400
and closed. See the [C reader](../src/c/README.md#reproduce-the-first-reader-checks)
for the separate comparison against Lean.

## How do production servers handle this?

We ran the same 25 body bytes through Kestrel, Go, Node and nginx. Each stored the three payload bytes and served them back on the same connection, at all 26 write boundaries. We also tried a fixed length, two chunks and a chunk extension.

**Reading past a trailer and delivering it to the handler are separate claims.** The nginx WebDAV test only exposed the stored bytes and the next response. Kestrel, Go and Node let us check the trailer in application code. We added the same check to our three examples.

That exposed a bug the original comparison missed. Blood returned the right body but preserved the spelling `x-NoTe` where our handler expected `x-note`. [Follow the six controls, the fix and the Lean proof](TRAILERS.md#what-the-handler-sees).

Then we sent the next request before reading the first reply. Our Node application returned `201 Created` followed by `404 Not Found` for the very item it had created. [See why correct response order missed the race](PIPELINING.md) and how we replayed it from a TLA+ counterexample.

On HEAD, six servers sent `Content-Length: 3` and Node omitted it. All seven sent zero content bytes. [See why both answers work](OUTBOUND.md) and why omitting a length can break reuse after 205.

On 205, the same Node application sent five bytes after the blank line. The other six sent none. [Follow the five bytes](OUTBOUND.md#when-can-the-client-report-success) into a TLA+ counterexample and the three client readers.

Closing the connection changed the header count by −1, 0 or +1 depending on the server. [See what happens when the writer has no room left](SECTIONS.md#how-many-fields-can-a-handler-return).

Go wrote four fewer bytes for the same label. All seven servers preserved two Link entries in order. [Which differences matter to a reader?](RESPONSE-FIELDS.md) · [What the clients published](RESPONSE-FIELDS.md#what-did-the-clients-publish)

We removed `TE: trailers` and its Connection option from a GET. Go, Node and nginx still sent the note. Kestrel's handler omitted it in both cases. Our three writers changed framing. [Which answer does HTTP require?](RESPONSE-TRAILERS.md#when-does-a-handler-send-trailers)

Go sent the declared trailer names in one order and the trailing fields in another. [Which order matters?](DECLARATIONS.md) Follow a comma from the RFC grammar through a Lean proof and a deliberate writer change.

Go, Node and nginx sent the same field name before and after the body. A reader could deliver both values in order and still be wrong. [See what the merged list lost](RESPONSE-TRAILERS.md).

[Compare all seven implementations, versions and test conditions](../comparison/boundary)

## How we build the specification

[RFC 9110](https://www.rfc-editor.org/rfc/rfc9110) defines what HTTP messages mean. [RFC 9112](https://www.rfc-editor.org/rfc/rfc9112) defines how HTTP/1.1 carries them on a connection. We compare those rules with existing servers, tests and historical failures. Then we write down which behavior HTTP requires and which behavior we choose.

We turn the rule into a property that can fail, check it against code or a model, and deliberately introduce a mistake.

When the rule is about what happens while something waits, we write it as a [Vigil](../vigil) scenario: who holds what, which event lets it go on, by when, and what follows otherwise. The scenario states the outcome it expects, and the mistake is written beside it as a variant that must fail. HTTP leaves most of these choices to the server, so the scenario is also where the choice gets a name and a value.

If the check still passes, we ask which observation is missing. In the echo example, checking the payload misses the read position. In a client, counting every request can still miss **which request owns the next response**.

**[Next · Three kinds of ambiguity →](DECISIONS.md)**

## Find a protocol rule

| Question | Chapters |
| --- | --- |
| What did the client ask for? | [Start lines](START-LINES.md) · [Targets and authority](TARGETS.md) · [Methods](METHODS.md) |
| What do we refuse on purpose? | [Not supported, and the CVE history behind it](NOT-SUPPORTED.md) |
| How long is the message? | [Framing decisions](FRAMING.md) · [Response writer](OUTBOUND.md) · [Field limits](SECTIONS.md) · [Field bytes and order](RESPONSE-FIELDS.md) · [Chunk extensions](EXTENSIONS.md) |
| What if the second request never leaves the client? | [Partial writes, cancellation and deadlines](CLIENT-PIPELINE.md#what-if-the-write-stops-at-byte-32) |
| Can an earlier request finish after a new one? | [Delayed delivery and two possible replies](DELAYED-DELIVERY.md) |
| Which request owns the next response? | [Client pipelines](CLIENT-PIPELINE.md) · [Server ordering](PIPELINING.md) |
| When can the application use the data? | [Streaming](STREAMING.md) · [Trailers](TRAILERS.md) · [Client delivery](DELIVERY.md) · [Borrowed upload sources](UPLOAD-SOURCE.md) · [Stopping a server read](REQUEST-END.md) · [Partial downloads](DOWNLOAD.md) · [EOF and the second send](CLIENT-EOF.md) |
| Which representation should the server send? | [Dates](DATE.md) · [Validators](VALIDATORS.md) · [Preconditions](CONDITIONS.md) · [Ranges](RANGES.md) |
| Can B finish while A stays idle? | [Independent connections, capacity and recovery](CONNECTIONS.md) |
| Can an open port lose a queued GET during restart? | [Which process owns the original connection](ACTIVATION.md) |
| Can a live listener lose a worker? | [Blood and native Rattle worker recovery](WORKER-RECOVERY.md) |
| Can one expired upload cancel its neighbors? | [Three readers and one shutdown deadline](READER-DEADLINES.md) |
| Who owns the 200 after two 103s? | [Server Early Hints and pipelined HEAD](EARLY-HINTS.md) |
| Can a cancelled upload deliver the last bytes? | [The result of the last C# read](READ-PUBLICATION.md) |
| Why did reading one more byte fail? | [Closing after the first chunk](PRODUCER-CLOSE.md) |
| Did a queued handler run after shutdown? | [A clean EOF can hide a second dispatch](SHUTDOWN.md) |
| Can the origin tell if a proxy repaired an incorrect Host? | [Absolute-form, OPTIONS and the proxy boundary](TARGETS.md#why-does-a-trailing-slash-matter) |
| How large may streamed content be? | [Limits and small chunks](CLIENT-POOL.md#how-large-may-it-be) · `Chunk` in [C#](../src/csharp/Server.cs), `earn_overhead` in [Blood](../src/blood/request_body.blood) and `earn` in [Rattle](../src/rattle/src/message.rs). |
| How does one client serve many hosts? | [Two limits, and who goes first](CLIENT-HOSTS.md) · `ClientHosts` in [C#](../src/csharp/ClientHosts.cs), [Blood](../src/blood/client_hosts.blood) and [Rattle](../src/rattle/src/client_hosts.rs). [`AsyncClientHosts`](CLIENT-HOSTS.md#how-do-they-differ) in Blood and Rattle holds no thread for a request. |
| What may a proxy pass on? | [Proxy rules and limits](PROXY.md) · [C# `Proxy.ForwardAsync`](../src/csharp/Proxy.cs), [Blood](../src/blood/proxy.blood) and [Rattle](../src/rattle/src/proxy.rs). |
| How should clients and servers do TLS? | [Our choice](TLS.md), with [what each library costs](../bench/tls) |
| Does a proxy keep the return path open after FIN? | [Two bytes through nginx and Go](UPGRADE-RELAY.md) |
| Did the peer refuse the switch or did the read fail? | [A reset after four bytes, a failed close and a deadline](SWITCH-FAILURE.md) |
| Can a cancelled CONNECT still return a tunnel? | [The ownership race and what the caller sees](RETIREMENT.md) |
| Who can use the connection next? | [Expect](../evidence/EXPECT.md) · [Pipelining](../evidence/OUTSTANDING.md) · [Handoff](HANDOFF.md) · [Deadlines and close](TEARDOWN.md) |

[What is implemented and still open](../docs/COVERAGE.md) · [Historical cases](../evidence/CASES.md) · [Run the experiments](../docs/guide.md)
