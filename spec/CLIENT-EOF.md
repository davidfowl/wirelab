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

## Which evidence supports each claim?

| Evidence | Claim and assumptions |
|---|---|
| [ClientBoundary](../lean/ClientBoundary.lean) | For arbitrary modeled read sizes, remaining debt depends only on their sum. For a valid prefix with known head and encoded lengths, the outstanding request is delivered exactly on completion. Reuse additionally requires persistence and no unowned bytes. The ambiguity theorem compares a payload with a longer payload sharing the same prefix. |
| [Rattle](../src/rattle/outbound/src/lib.rt) and [Lean](../lean/ClientReuseGate.lean) | After a successful read, the [caller](../src/rattle/src/connection.rs) restores its reader only if the peer allows persistence and the read-ahead buffer is empty. Lean checks all results allowed by the translated clauses. It assumes that the caller supplies truthful completion, close and buffer observations. |
| [ClientEOF](../tla/ClientEOF.tla) | FIN can arrive while data is still queued. The bounded model separates consumption, publication, reported readiness and the next request. A client that misreports readiness but still refuses the send passes when we omit the reporting invariant. |
| [Loopback](../conformance/run.py) | The actual public libraries parse the bytes. The extracted observer and Lean agreed at all 399 offsets on transport termination, result length or failure, and reuse. The lengths and framing class are supplied by the vectors. Lean does not parse the raw status line, chunk grammar or field values in this check. |

Rattle rejected ignoring close, tolerating one extra byte and always retiring. Removing just the requirement to preserve reuse let the always-retire implementation pass. Lean rejected the weakened clauses. The [controls](../evidence/check-native-grant.py) test the specification and implementation separately.

C# marks the connection unavailable before attempting transport output and [disposes it on failure](../src/csharp/ClientConnection.cs). [Blood](../src/blood/connection.blood) clears readiness before the first write. Its owner still has to close the descriptor. Rattle takes the reader out of the connection before writing. These ownership paths have loopback evidence. The proof of the Rattle decision does not verify all three callers, cancellation races or the operating system.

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
python evidence/check-client-boundary.py
python comparison/eof/run.py ../comparisons/h11
```

Open questions include transport resets, explicit application cancellation, streaming delivery through the public APIs and a proof that each compiled reader reaches exactly the boundary supplied to the model.
