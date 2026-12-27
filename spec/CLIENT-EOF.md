# What did the client learn from EOF?

A client receives all four bytes of a response body. Can it commit the result? Can it send another request on that socket?

[Go and h11](../comparison/eof) exposed all four bytes at **19 different cut points** where both readers subsequently reported an incomplete message. The client still needed the chunk delimiter, last chunk, trailer field and final empty line. That difference matters to a downloader that marks a file complete or an application that writes a cache entry.

## One response, 125 places to stop

Take [`eof.hints-trailer`](../conformance/cases.json). The first head is a 103 Early Hints. The final response uses chunked framing. Here are the bytes after the two heads. The escapes stand for individual wire bytes.

```text
1;a=b\r\na\r\n3\r\n\x00\xffb\r\n0\r\nX-End: yes\r\n\r\n
```

```mermaid
flowchart LR
    A["89 bytes<br/>Both heads complete"] --> B["105 bytes<br/>All four payload bytes"]
    B --> C["110 bytes<br/>Zero chunk received"]
    C --> D["123 bytes<br/>Final CR received"]
    D --> E["124 bytes<br/>Final LF received"]
    B --> F["EOF here leaves an incomplete response"]
    C --> F
    D --> F
    E --> G["Publish and allow GET /2"]
```

A cut counts bytes received, starting at zero. For cuts **105 through 123 inclusive**, a streaming consumer can have the same application data as at cut 124. [RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) requires the trailer section to end. [§8](https://www.rfc-editor.org/rfc/rfc9112#section-8) requires an incomplete response to be recorded as incomplete. Our buffered APIs withhold the result altogether. A streaming API can return data early and expose terminal failure separately. Applications using one must check the terminal result.

## The same EOF can also mean success

Consider three payload bytes followed by an orderly FIN after a valid final head. The client sent an ordinary GET.

| Framing | Buffered result | Next send on the same object |
|---|---|---|
| Content-Length 4 | Incomplete | Refused |
| Content-Length 3, Connection close | Complete at byte 3, even before FIN | Refused |
| No length and no transfer coding | Complete at FIN, containing three bytes | Refused |

For the last row, a sender that intended to send three bytes and a sender that intended four but stopped after three produce identical observations. [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) describes this ambiguity. A server can avoid it by choosing explicit framing. A reset, timeout or failed transport integrity check is outside this orderly-FIN experiment.

There is a fourth case. A complete, persistent response with no unowned read-ahead permits another send under this library policy. The origin keeps its write side open and waits for that request. This makes a client that unnecessarily waits for FIN observable. It also tests a positive obligation that a client which always closes would fail.

## Why the second call matters

The earlier short-body case expected the executable to exit on its first error. That checks publication. It cannot tell whether the connection object is still usable. We changed a [temporary .NET build](../evidence/check-client-boundary.py) so that a failed exchange restored the ready state. The old test still passed. The new probe fed it the **same short reply**, tried a second call and saw the first byte of another GET.

The [portable adapter](../conformance#eof-and-a-second-send) checks three observations for every cut.

1. Which result reached the buffered caller, including the exact body?
2. Did the public API report readiness after each call?
3. Did an actual GET reach the origin, or did the second call fail locally?

The probe attempts both calls, including after an error. It runs identical vectors against [C#](../tests/library/csharp/EofProbe.cs), [Blood](../tests/library/blood/eof.blood) and [native Rattle](../src/rattle/checks/eof.rs). Six vectors cover 399 byte offsets. Sending each prefix whole and in one-byte writes gives 798 connections per library. TCP may combine those writes into fewer reads.

## When 798 passing tests miss one byte

We changed just one argument in a disposable C# build. The method that decides reuse compiled to **identical instructions** in both builds.

```diff
- return (result, ClientReuse(close, end - pos));
+ return (result, ClientReuse(close, 0));
```

All 798 EOF schedules still passed. Each test stops at or before the message boundary. None gives the client a byte beyond it. Even the second GET cannot distinguish these implementations when the caller really has zero unread bytes.

The [controlled transport](../tests/library/csharp/WindowProbe.cs) offered the same 42-byte fixed-length response followed by a single `H`. It varied the amount of data returned per read.

| Read width | Last read | Total fetched | Decoded body in hex | Actual client | Altered caller |
|---|---|---|---|---|---|
| 2 | Bytes 41–42 | 42 | `61 00 ff 62` | Ready | Ready |
| 4 | Bytes 41–43 | 43 | `61 00 ff 62` | Refused | Ready |

The application receives the same four content bytes. What changes is the evidence available to the client. At width 2 the client has never seen the extra byte. At width 4 it has read a byte with no outstanding request to own it. [RFC 9112 §9.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.2) covers response association. Retiring on **any** such buffered byte and requiring reuse at a clean persistent boundary are our policies for this sequential API. A client with two outstanding requests could legitimately have started reading the next response.

```mermaid
flowchart LR
    A["Read 40 bytes"] --> B["Read 2 more"]
    A --> C["Read 3 more"]
    B --> D["42 consumed, 0 buffered"]
    C --> E["42 consumed, 1 buffered"]
    D --> F["Publish and allow another send"]
    E --> G["Publish and retire"]
    E -. "Caller supplies 0" .-> F
```

[ClientWindow](../lean/ClientWindow.lean) proves the accounting rule for a reader that refills an exhausted buffer and advances only within the available bytes.

```text
total consumed + (end - pos) = sum of bytes returned by reads
```

Once the parser consumes the exact response, the check on the last buffer accounts for all previous reads too. The [portable adapter](../conformance/ReuseAdapter.lean) connects that check to the outstanding request queue for any number of accepted interim responses. A different buffer design needs its own accounting argument. The test cannot establish what is still in the socket.

The [.NET inspector](../verification/client_reuse.py) checks the subtraction and the construction of the returned tuple in the compiled async method. The Blood check follows `Bytes.len` into the helper and the result bit into the store at the pinned field offset. Both checks reject passing zero. The [Lean proof](../lean/ClientReuseGate.lean) checks the Release helper's instruction sequence, a translation of the matched pre-optimization [Blood IR](../verification/ir/client_reuse.template) and every implementation satisfying the Rattle clauses. It rejects changing either extracted comparison from zero to one.

The immediate call checks are structural. They trust the metadata reader, IR matcher, layout and the interpretation of the selected instructions. They cannot show that every path reaches this code with the right close flag and cursor values. A complete proof still needs to connect the reader's refills, advances and failures to the model. All three libraries now pass these 745 schedules with [controlled reads](../conformance#control-the-last-read).

## Did the client see EOF or an error?

The next read matters when it supplies the message delimiter. Consider the same nineteen bytes in two executions.

```text
HTTP/1.1 200 OK\r\n\r\n
```

The status and field section are complete. An ordinary GET with this response has no explicit content length or transfer coding. [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) makes the reply close-delimited. [§8](https://www.rfc-editor.org/rfc/rfc9112#section-8) allows completion on close unless the underlying connection signals an error.

| Received prefix | Next transport result | What the buffered caller sees |
|---|---|---|
| Complete head, 0 content bytes | Orderly EOF | 200 and an empty body. Retire. |
| Same bytes | Read failure | No response. Retire. |
| Complete head, 4 content bytes | Orderly EOF | 200 and those four bytes. Retire. |
| Same bytes | Read failure | No response. Retire. |
| A different head specifying length 4, followed by four bytes | Failure queued for the next read | Publish the complete response. The client need not make that read to finish this message. |

A client that closes the connection in both of the first two rows can still get publication wrong. The [temporary .NET build](../evidence/check-client-boundary.py) catches an I/O exception during a close-delimited body read and converts it to a zero-byte read. The test records both what the transport returned and what the application received. The altered client published a 200 at byte 19 after experiencing a read failure.

The [portable experiment](../conformance#distinguish-a-read-error-from-eof) supplies identical valid prefixes paired with EOF and a read error. Each prefix is delivered whole and one byte at a time. At length zero or one there is only one distinct width. This gives `(399 × 2 − 12) × 2 = 1,572` schedules per client. The earlier 745 read-ahead schedules cover a different question. None of these controlled schedules counts toward the eleven loopback profiles.

All three clients use their public connection and request APIs. The test layer supplies no expected boundary, status or body.

| Library | What controls the read | What remains outside this check |
|---|---|---|
| [.NET 11](../tests/library/csharp/WindowProbe.cs) | A duplex stream returns bytes, zero, or throws an IOException. | Real socket cancellation and completion races |
| [Blood](../tests/library/blood/window.blood) | A test implementation of the Net effect appends bytes to the caller's receive buffer or reports a connection reset. | Host descriptor, poller and OS behavior |
| [Native Rattle](../src/rattle/checks/window.rs) | The client's [transport interface](../src/rattle#client-transports) supplies short reads and a connection reset through the same buffered reader as TCP. | Socket deadlines, partial upload writes and real half-close behavior |

EOF and error are synthetic transport results. These tests do not force a kernel to deliver bytes before a TCP reset. The implementation can report a generic failure to its caller. The observation required here is that it withholds the reply and refuses reuse. Applications needing separate diagnostics for broken framing and a failed transport still need that distinction in their API.

## Which evidence supports each claim?

| Evidence | Claim and assumptions |
|---|---|
| [ReadEnd](../lean/ReadEnd.lean) | For a valid prefix, prove when the next read is needed and whether the outstanding request is delivered. After a complete close-delimited head, the result of that read changes publication even with no content. The observer and Lean also agree at all 1,572 schedules on terminal observation, length or failure, and reuse. |
| [ClientBoundary](../lean/ClientBoundary.lean) | For arbitrary modeled read sizes, remaining debt depends only on their sum. For a valid prefix with known head and encoded lengths, the outstanding request is delivered exactly on completion. Reuse additionally requires persistence and no unowned bytes. The ambiguity theorem compares a payload with a longer payload sharing the same prefix. |
| [Rattle](../src/rattle/outbound/src/lib.rt) and [Lean](../lean/ClientReuseGate.lean) | After a successful read, the [caller](../src/rattle/src/connection.rs) restores its reader only if the peer allows persistence and the read-ahead buffer is empty. Lean checks all results allowed by the translated clauses. It assumes that the caller supplies truthful completion, close and buffer observations. |
| [ClientEOF](../tla/ClientEOF.tla) | A terminal read can be queued behind unread bytes. The checker maps a model that treats a failed read as EOF to the 19-byte case. Removing the publication invariant lets that model pass. The bounded model separates consumption, publication, reported readiness and the next request. A client that misreports readiness but still refuses the send passes when we omit the reporting invariant. |
| [Loopback](../conformance/run.py) | The actual public libraries parse the bytes. The extracted observer and Lean agreed at all 399 offsets on transport termination, result length or failure, and reuse. The lengths and framing class are supplied by the vectors. Lean does not parse the raw status line, chunk grammar or field values in this check. |

Rattle rejected ignoring close, tolerating one extra byte and always retiring. Removing just the requirement to preserve reuse let the always-retire implementation pass. Lean rejected the weakened clauses. The [controls](../evidence/check-native-grant.py) test the specification and implementation separately.

C# marks the connection unavailable before attempting transport output and [disposes it on failure](../src/csharp/ClientConnection.cs). [Blood](../src/blood/connection.blood) clears readiness before the first write and closes the descriptor when a send or a pipeline ends without restoring it. The owner still calls `close`, which then does nothing. Rattle takes the reader out of the connection before writing. These ownership paths have loopback evidence. The proof of the Rattle decision does not verify all three callers, cancellation races or the operating system.

## Reproduce

After [building the public adapters](../tests/library), isolate the last missing LF or run all three clients.

```sh
source env.sh
python conformance/run.py --port 0 --case eof.hints-trailer --cut 123 eof -- tests/library/blood/checks --eof '{port}'
python conformance/run.py --port 0 eof -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll --eof '{port}'
python conformance/run.py --port 0 eof -- tests/library/blood/checks --eof '{port}'
python conformance/run.py --port 0 eof -- src/rattle/bazel-bin/handler_checks --eof '{port}'
python conformance/check.py --lean --tlc ../scratch/tla2tools.jar
python evidence/check-native-grant.py --outbound
dotnet build verification/inspect -c Release
python conformance/window.py --endings -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll --window
python conformance/window.py --endings -- tests/library/blood/checks --window
python conformance/window.py --endings -- src/rattle/bazel-bin/handler_checks --window
python evidence/check-client-boundary.py
git submodule update --init --depth 1 -- comparison/sources/h11
python comparison/eof/run.py comparison/sources/h11
```

The [download observer](DOWNLOAD.md) records writes before failure across all three public clients. OS delivery during TCP resets, cross-transport cancellation and proof that each compiled reader reaches exactly the modeled boundary remain open.

[retry.vigil](../vigil/models/retry.vigil) states when a request may be sent again: its server dies before the request, after the work or after the reply, and the work must be done at most once. It is a model, and no build is checked against it yet.
