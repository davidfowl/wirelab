# HTTP/1.1 body delivery and completion

This chapter specifies an incremental receiver and the streaming echo application.
It applies after start-line and field processing has selected a framing mode.
The echo route is an observable test of the application interface. HTTP does
not require echo, duplex processing or an 8 KiB block size.

## Observable events

A receiver exposes zero or more nonempty payload blocks followed by exactly
one terminal event. Completion reports the trailer section separately and
leaves any suffix for the next exchange. Failure invalidates reuse and
leaves the body incomplete, even if earlier payload bytes reached the
application. A handler that needs atomic delivery must stage its work
until completion. Already delivered bytes cannot be revoked.

| Mode | Payload | Completion | On EOF or timeout before completion |
|---|---|---|---|
| Empty | None | Immediately after the header section | An incomplete head fails |
| Fixed length N | Exactly the first N octets after the head | On the Nth octet, immediately for zero | Fail and close |
| Final coding chunked | Chunk data only, in order | After the last chunk, trailers and terminating empty line | Fail and close |
| Close-delimited response | All bytes until clean EOF | Only clean EOF, no reuse | Timeout or transport error fails |
| Protocol handoff | None through this interface | Transfer the untouched suffix to the new owner | The new owner decides |
| Rejection | None | No completion | Close |

These boundaries follow [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3),
[§7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) and
[§8](https://www.rfc-editor.org/rfc/rfc9112#section-8). An EOF-delimited
response cannot distinguish every orderly truncation from success.
A timeout is never a substitute for EOF.

## Obligations

**S1 · Partition independence.** For fixed length N and any list of read
buffers R, concatenated delivery equals the first N octets of concat(R).
The remainder equals concat(R) after dropping N octets. Each block uses
at most its source read's length. After a prefix P, resume with
max(0, N − length(concat(P))) remaining. An empty application write must
not cause a final chunk. Read sizes, write sizes and chunk boundaries
need not coincide. [Pump.sends, retains, bounded and split](../lean/Pump.lean)
and [Writes.emptyWrite](../lean/Writes.lean) quantify over finite lists.

**S2 · Preserve order across layers.** On successful decoding, re-encoding
the blocks as chunks and decoding again must preserve the payload and two
independent suffixes. The request suffix belongs to the next inbound
message. The response suffix belongs to the next outbound message.
Pump.exactRelay establishes this for the fixed-length relay and canonical
chunk writer. The proof starts with a payload length. For chunked input,
deriving payload slices from extensions, delimiters and trailers is
a separate obligation.

**S3 · No premature success.** On the streaming echo route, a 200 head
can precede completion of the inbound body. Only a successful terminal
input event permits the final response chunk. A read failure, invalid
trailer, write failure or cancellation after commitment must stop output,
omit the final chunk and terminate the connection. Before commitment,
the server can still send an appropriate error response. No retry of a
partially written block is allowed without tracking its accepted prefix.
Pump.premature proves failure to decode interrupted output for every fuel
value, assuming a truthful completion flag and complete preceding chunks.
[The negative control](../evidence/check-pump.sh) ignores that flag.
A partial data write and the correctness of the completion flag itself
remain implementation obligations.

**S4 · Reuse requires both sides.** A sent response does not discharge the
request body. Consume the whole body or close as required by
[RFC 9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3).
A failed drain, accepted handoff or exhausted request quota precludes
another HTTP dispatch. [Cycle.nextIff](../lean/Cycle.lean) describes the
exchange boundary. It assumes the two progress reports are correct.

**S5 · Flow control is local policy.** Each listener caps decoded requests
at 16 MiB. The streaming endpoints relay at most 8192 payload bytes per
application write and wait for that write before another read. This is
a block bound. Runtime queues, socket buffers, concurrent requests,
unread trailers and scheduler delays require separate resource bounds.
No progress guarantee is possible if a peer stops reading indefinitely.
Clients of this route should consume output while uploading.

## Executable evidence

From the project root after a build, run `source env.sh`, then
`Logging__LogLevel__Default=Warning python -m tests.streaming.stream_checks`. For native
Rattle set `RATTLE_EXE=src/rattle/bazel-bin/wire`. The normal compatibility
run uses rustc. The harness owns its listeners and sends only loopback traffic.

| Listener | Implementation | Limitation |
|---|---|---|
| 18090 | [Kestrel](../comparison/kestrel/Program.cs) reads and flushes asynchronously | Framework parser, backpressure and cancellation trusted |
| 18091 | [Blood](../comparison/blood-http/stream.blood) uses next_head and ChunkedDecoder, four accept workers | One connection loop with nonblocking [socket operations](../comparison/blood-http/transport.blood), 10 s per head and 30 s per body and reply. Each active exchange occupies a worker |
| 18092 | [Dialect adapter](../src/rattle/src/fixture_server.rs) uses [a bounded pump](../src/rattle/src/message.rs) for both buffered and streaming operations | Eight blocking workers and per-operation timeouts. Native build pending |

[The socket suite](../tests/streaming/stream_checks.py) withholds all but nine octets
until the response delivers those nine bytes, even within a single
unfinished chunk. It checks 100 Continue, short fixed and chunked input,
EOF during trailers, a second pipelined request, and isolation from two
stalled uploads. A mixed pipeline alternates buffered and live routes over fixed and chunked framing and checks one 1,000-request quota. [The deadline check](../tests/server/deadline_checks.py) adds partial input halfway through the header interval to test that the deadline stays fixed. A reset or EOF without another response byte is accepted
after truncation. [The sink test](../src/rattle/compat_tests.rs) injects
short writes and a broken sink. These observations sample schedules and
do not establish end-to-end transport correctness.

## Client delivery and completion

Run `python -m tests.client.download_checks` after building. The local origin on 18093
sends 103 followed by 200, writes two binary bytes, and waits for those
bytes on the client's stdout before sending more. The `download` command
performs one GET to /1. Its raw output is provisional until exit status
zero. A downstream consumer that needs atomicity must stage changes until
that signal. The CLI never pools this connection. Each implementation caps
decoded bodies at 16 MiB. Output to a blocked pipe can still stall progress.

* [Direct C#](../src/csharp/FixtureExchange.cs) streams to stdout through the same bounded pump as the server.
* [Direct Blood](../src/blood/exchange.blood) uses one owned socket per connection and the shared incremental body decoder.
* [Dialect](../src/rattle/src/client.rs) pumps through a flushing writer.
* [C# HttpClient](../comparison/kestrel/Exchange.cs) and [Blood HttpStream](../comparison/blood-http/exchange.blood) run as separate comparison targets.

[RFC 9112 §§6.3, 7.1 and 8](https://www.rfc-editor.org/rfc/rfc9112#section-8)
distinguish three cases. A fixed body ends at its exact count. A chunked
body needs a last chunk and the entire trailer section including the empty
line. An orderly EOF completes a close-delimited body, where intent to
send more bytes is unknowable. Transport errors are distinct from orderly EOF.
`Download.Complete` in [Pump.lean](../lean/Pump.lean) covers the final
decision after successful head parsing, body bounds and decoding, with
pending meaning no terminal event so far. For a fixed length the decoder
must partition surplus before passing the count. The proof equates a Boolean
test with an inductive relation under arbitrary repartitioning of the same
decoded bytes and identical final event. It does not derive events from TCP
or prove prompt delivery. The negative control changes chunked EOF to
success and requires Lean to reject the proof.

[AnTT](../antt/src/Lib.antt) also checks the event trace for an arbitrary
count of data blocks followed by the zero chunk, any number of valid
trailer fields and an arbitrary suffix. EOF in place of the blank line
fails irreversibly. The blank line finishes the message. The model freezes
the verdict and does not account for consumption of the suffix. Changing a
trailer field to reset the phase to body reading breaks the invariant.
[Separate checker run](../evidence/antt-download.log).

## Every cut

[Go's incomplete chunk test](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/internal/chunked_test.go#L216-L232)
tries each short prefix through the zero-size line. Its chunk reader
hands off before the trailer section. [Kestrel's connection test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/ChunkedRequestTests.cs#L942-L983)
starts a body read and closes the sending side after a single size digit.
[nginx's pipeline and discard cases](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/body_chunked.t#L123-L135)
look for evidence from a later request. These observations led to three
different questions about one exchange.

1. Which bytes can the application see before EOF?
2. Is the request complete, including the trailer terminator?
3. Can the next request take ownership of the unread suffix?

[ChunkStream](../lean/ChunkStream.lean) consumes bytes one at a time.
It tracks partial sizes, pending LF, remaining payload, data CRLF,
the empty trailer section and a completed suffix. Its payload and suffix
lists record observations for proofs. They are not a storage design.
The independent batch decoder [Chunks.decode](../lean/Chunks.lean)
uses list slicing and recursion on the number of permitted size lines.
The decoders share the hexadecimal digit function.

| Lean result | Quantified claim |
| --- | --- |
| exactDecode and segmented | For any finite input, any segmentation including empty reads, and the same size-line allowance, both decoders return the same success pair or neither succeeds. |
| roundTrip | Any sequence of application writes, segmented independently on receipt, yields the concatenated data and untouched suffix after canonical serialization. |
| irrevocable | Additional bytes after completion go exclusively to the suffix. |
| properPrefix | If the batch decoder accepts exactly at the end, every proper prefix is incomplete for that allowance. |

The model covers arbitrary binary data and empty trailer sections without
extensions. It does not classify failure versus need for more input.
[TrailerBody](../lean/TrailerBody.lean) separately covers canonical
trailer fields. The incremental extension grammar, deployment limits and
a refinement proof for each server loop remain open.

**Local response policy.** RFC 9112 §§7.1 and 8 require the body to be
treated as incomplete. Section 8 permits an error response. Our direct
servers choose 400 and close for a truncated framed request when no final
response has started and the write side is usable. An earlier 100 leaves
that choice open. Once a streaming 200 starts, close without the final
chunk. Idle EOF between exchanges produces no response.

[EOFIL.cut](../lean/EOFIL.lean) composes properPrefix with a restricted
decoder for the [C# exception regions](../verification/eof_path.py). It checks
the emitted EndOfStreamException filter around Pump and GetResult, the
InvalidDataException translation, the outer filter, commitment check and
the 400, close and zero-length arguments at the write. It assumes a short
read raises that exception at that site and the commitment bit is accurate.
The extractor, metadata resolver, CLR exception dispatch, status rendering
and successful socket writes remain trusted. AnTT afterContinueEOF and
afterCommitEOF check the corresponding response history for any number
of hints in an event model.

**Experiment.** A [Lean trace](../lean/EmitChunkStream.lean) and an
[independent byte construction](../tests/streaming/chunk_stream_checks.py) agree on all
48 prefixes of a 47-byte body. The payload includes NUL, FF, CRLF and an
embedded zero line followed by apparent HTTP text. At cut 46, all 26
payload bytes are available. The last LF is still missing. The streaming
test waits for the exact exposed payload before half-closing the input.
At cut 47 it queues a second request and requires the exact health reply.
These are controlled write schedules. TCP can partition them further.

[Observed results](../evidence/chunk-stream.log) cover 303 exchanges
across C#, Blood and rustc compatibility, including idle EOF and fixed
and chunked short bodies after 100. A separate [discard check](../evidence/DRAIN.md)
tests 32 more cuts per server. Lean rejects completing on the zero line
and discarding the suffix. [Reversing the compiled filter](../evidence/check-eof.py)
makes the modified C# server close silently after 100. Lean proves that
changed decision and rejects the intended theorem.

Run from the project root with the direct builds and inspector available.

```sh
source env.sh
bash evidence/check-chunk-stream.sh
python -m tests.streaming.chunk_stream_checks
python -m tests.server.drain_checks
python evidence/check-eof.py
bash evidence/check-antt.sh
```

## An incomplete request head

[RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8) allows
a server to send an error when the request is incomplete. Our local
policy for an orderly peer write shutdown before a final response follows.

| Request state | Direct listener behavior |
|---|---|
| No byte of the next request | End the connection silently |
| Nonempty prefix of a valid head, including a whole request line with missing fields | Send an empty 400 with Connection close, if still writable |
| Complete head | Apply normal framing and method rules |

Timeout, socket reset and an already committed response have separate
rules. A response to an invalid field that is already detectable need
not wait for EOF.

[Before the change](../evidence/head-eof-before.log), C# closed silently
for all of these incomplete prefixes. Both choices are permitted. The
difference exposed an unstated project policy. The C# [request reader](../src/csharp/Server.cs)
now waits for the first byte in the session, before it calls the line
reader and its EOF handler. It accepts bytes already buffered from the preceding read.
Subsequent field lines always count as part of a started message.

### Does CRLF by itself start a request?

[RFC 9112 §2.2](https://www.rfc-editor.org/rfc/rfc9112#section-2.2) recommends
ignoring at least one empty line before a request. Our C# reader ignores
one complete CRLF. The response to an orderly write shutdown therefore
depends on exactly where the stream ends.

| Bytes received before EOF | Reader waiting for input | Result |
|---|---|---|
| None | First request-line byte | Silent close |
| `\r` | LF to finish the first line | 400 |
| `\r\n` | First request-line byte after the ignored line | Silent close |
| `\r\nG` | Remainder of the request line | 400 |
| `GET / HTTP/1.1\r\n` | First field or end of fields | 400 |

A proof about the first read and the fields missed the extra read after
CRLF. The old extractor stopped on the third call. [HeadEOF.prefixCut
and exactAfter](../lean/HeadEOF.lean) now cover the cuts within that prefix
and count request bytes after it. HeadEOF.exact retains the ordinary case.

### What connects the proof to .NET?

[The extractor](../verification/head_path.py) finds all three call arguments
in the Release assembly. It checks the synchronous awaiter path, the
empty-line branch, the local passed to the parser and the field loop.
It also finds the wait for input before each of the two start-line reads
and none before the field read. Lean checks what EOF means at each read
and the exception translation. At the successful
quota branch it checks that the store clears the same commitment flag
that the [outer handler](../lean/EOFIL.lean) reads.

This is a restricted CIL interpretation. We assume the session reaches
the corresponding read without an intervening change to commitment,
the input prefix is tracked correctly, Fill preserves unread input and
LineBytes raises on EOF. The metadata reader, async suspension and
resumption, exception dispatch and transport remain trusted. The proof
selects a response. Delivery over a socket is tested separately.

The [shared wire test](../tests/server/head_eof_checks.py) and its
[historical results](../evidence/head-eof-live.log) cover 51 cuts of a
50-byte GET head, fresh and after one request. The [original compiled
controls](../evidence/head-eof-proof.log) covered two arguments.

The [current C# check](../evidence/check-head-eof.py) rebuilds Direct.dll
and Http11.dll and runs Lean on both. It exercises Direct.dll at 51 cuts
without the prefix and 53 with it, following zero, one and two complete
requests. Each case checks any preceding responses before the final
outcome. Removing either wait, adding one before the fields, reversing the empty-line
branch or incorrectly treating request three as already committed changes
a loopback result. Each altered assembly must also fail the corresponding
theorem or extractor check.

```sh
source env.sh
dotnet build src/csharp -c Release
dotnet build verification/inspect -c Release
RATTLE_EXE=src/rattle/bazel-bin/wire python -m tests.server.head_eof_checks
bash evidence/check-chunk-stream.sh
python evidence/check-head-eof.py
```

## A 200 head before the first request byte of content

On the direct /stream route, the response head commits the status. The
server may send content while it reads the request. Under this route's
contract, the server must withhold the final response chunk until the
entire request body, including any trailer terminator, has been read.
A premature EOF after the head must end this exchange without a second
status line. The reader may receive part or all of the echo before EOF.
The client must classify the incomplete response as failed.

The [loopback test](../tests/streaming/stream_boundary_checks.py) reads the 200 head
before sending even the first content byte. It runs with and without
100-continue. The fixed body has three octets. The chunked body carries
the same three octets across two chunks and includes a trailer. At each
proper cut it chooses between two continuations.

* Finish the request and append GET /health. Check the exact echo, final
  chunk, second response and EOF in order.
* End the write side. Check that any emitted data is a prefix of the
  payload actually supplied and that no final chunk appears.

The [results](../evidence/stream-boundary.log) cover 198 completed and
198 interrupted exchanges across the three native implementations.
TCP may combine the writes. Reading the complete head first enforces
the ordering between that head and the first body byte.

[FixedDrain](../lean/FixedDrain.lean) proves exact suffix preservation
and failure on every proper cut for a fixed-length reference reader
under arbitrary packet segmentation. It assumes the right length and
entry position. The omitted theorem shows why the sender matters.
When it omits one declared octet, even a correct reader consumes the
first octet of the next message. [SegmentedTrailers](../lean/SegmentedTrailers.lean)
addresses the modeled chunked encoding. These proofs do not establish
that the three streaming loops always implement the reference readers.

Reproduce from the project root after building the direct targets.

```sh
source env.sh
lean lean/FixedDrain.lean
RATTLE_EXE=src/rattle/bazel-bin/wire python -m tests.streaming.stream_boundary_checks
```
