[Specification guide](README.md) / [Response framing](FRAMING.md) / **Buffered response writer**

# How many bytes follow the response head?

A client sends HEAD and GET for the same resource without waiting between them. The selected representation is the three bytes `abc`. The server writes the following stream, with unrelated headers omitted.

```text
HTTP/1.1 200 OK\r\n
Content-Length: 3\r\n
\r\n
HTTP/1.1 200 OK\r\n
Content-Length: 3\r\n
\r\n
abc
```

The heads are identical. A reader that always consumes the advertised length takes `HTT` from the next status line. To locate the boundary, the reader needs to know which request owns this response.

```mermaid
flowchart LR
    A["200 with length 3"] --> B{"Which request?"}
    B -->|HEAD| C["Consume 0 bytes"]
    C --> D["Next byte is H"]
    B -->|GET| E["Consume 3 bytes"]
    E --> F["Content is abc"]
```

## What HTTP permits

[RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) gives HEAD, 204 and 304 priority over length fields. [RFC 9110 §8.6](https://www.rfc-editor.org/rfc/rfc9110#section-8.6) separately constrains **whether a sender may write the field**. The table shows our buffered final responses **without negotiated trailers**. A GET with [negotiated metadata](RESPONSE-TRAILERS.md#when-does-a-handler-send-trailers) can instead use chunked framing. CONNECT and protocol switches have [separate ownership rules](HANDOFF.md).

| Response | Handler supplies | Content-Length on the wire | Bytes after the blank line |
| --- | --- | --- | --- |
| GET 200 | `abc` | 3 | `abc` |
| HEAD 200 | The same representation as GET | 3 | None |
| 204 No Content | Empty | Forbidden | None |
| 304 Not Modified | Empty | Omitted by this library | None |
| GET 205 Reset Content | Empty | 0 | None |

For HEAD the caller supplies the bytes it would return on GET. The writer computes the length and suppresses the body. A server can also omit this field. For 304, HTTP permits the size of the corresponding 200 representation. Our handler supplies no such size, so the library omits the field. An empty handler buffer does not imply that the selected representation has length zero.

A 205 after GET follows ordinary framing. [RFC 9110 §15.3.6](https://www.rfc-editor.org/rfc/rfc9110#section-15.3.6) forbids generating content. We write an explicit zero to make the end visible on a persistent connection. A [chunked sender](DECISIONS.md#can-an-empty-response-still-occupy-five-bytes) has another valid option.

## What happens if we leave out one rule?

We removed one clause from the [native Rattle contract](../src/rattle/outbound/src/lib.rt).

```rust
ensures { status ≡ 205 → size ≡ 0 → result ≡ 2 }
```

Here `1` means omit length and body. `2` means write the length alone. We changed the implementation to return `1` for an empty 205. Rattle proved that function against the remaining clauses. Lean then checked the two possible outcomes of the weakened contract for a GET.

| Accepted by the weakened contract | Reader sees | Can the reader locate the next response? |
| --- | --- | --- |
| Omit length | A response delimited by connection closure | No. The next status line would still belong to this message. |
| Send length zero | A fixed-length response of zero bytes | Yes. The next byte belongs to the next response. |

Restoring the clause makes Rattle reject the changed function. Lean also proves that the **entire** contract now determines a unique outcome for every modeled status, size and HEAD flag. [The experiment](../evidence/check-outbound.py) uses temporary files.

## How the proof reaches the implementations

The body plan has four outcomes. Reject the response before sending it, omit both length and content, write only length, or allow content. The last plan defaults to a length and body. Only this plan permits a second decision to select chunked framing for trailers. The length proofs below assume the default path. Invalid final statuses and forbidden content produce an empty 500 and close under local policy. An application can itself choose a valid 500, which may permit reuse.

| Evidence | What was checked | Assumptions |
| --- | --- | --- |
| [Native Rattle](../src/rattle/outbound/src/lib.rt) | The total function meets 14 postconditions. The [Bazel audit](../evidence/check-rattle-plan.py) traces the component through the library to the three application verdicts. | The [caller](../src/rattle/src/lib.rs) supplies the right inputs and uses the returned code correctly. |
| [Blood](../src/blood/application.blood) | The [extractor](../verification/outbound.py) matches the complete unoptimized [LLVM helper](../verification/ir/response_plan.template) and checks for its call in the encoder. Lean checks the unsigned comparisons and results. | Matching a call does not establish execution on every path. Optimization, storage and writes remain trusted. |
| [.NET 11](../src/csharp/Application.cs) | The [inspector](../verification/inspect/Program.cs) checks the signature and enum. Lean recognizes all 63 CIL bytes, including signed status comparisons, and checks the resulting decision. | This is a restricted instruction model. The async caller, JIT, runtime and transport remain outside it. |

[Outbound.boundary](../lean/OutboundIL.lean) connects these results to the [reader policy](../lean/Policy.lean). Given a result satisfying the translated Rattle clauses, the two extracted decisions agree. For accepted output, if the head accurately encodes the selected length and the method and status are correlated correctly, reading the modeled body leaves every following byte untouched. This holds for arbitrary finite bodies and suffixes. This first theorem starts after the head. The next one moves the boundary back by one field.

## From decimal digits to the next response

The first proof supplied the length to the reader. What if the decision is right, but the writer formats the wrong number? Consider a ten-byte representation and a GET immediately after HEAD. The reader starts at the last field.

```text
Content-Length: 10\r\n\r\nHTTP/1.1 200 OK\r\n…
                ^^        ^
                10        H starts the next response
```

[ResponseLength.finish](../lean/ResponseLength.lean) formats a natural number by repeatedly dividing by ten. The decoder gets the status, the request’s HEAD flag and the bytes. It has to find the line ending, parse the decimal, consume the blank line and decide whether to skip any body bytes. No offset or size is passed to the decoder.

| Claim | How to read it |
| --- | --- |
| `roundTrip` | The existing [decimal parser](../lean/Decimal.lean) reads the rendered number back exactly within its 16 MiB limit. A larger rendered number fails that check. This is a model limit, independent of HTTP’s decimal grammar. |
| `segmented` | Every partition of the digits, including empty fragments, gives the same number. This covers the digit scanner. It leaves transport buffering and finding the field across reads open. |
| `recover` | Reading the generated last field and blank line returns the intended length or its absence, followed by the untouched input. |
| [`Outbound.wireBoundary`](../lean/OutboundIL.lean) | For accepted plans in that size range, the compiled decision models agree with the native contract and the modeled reader leaves exactly the original suffix, for **every** body and suffix. |

We changed only the model writer to declare one extra byte. The proof of `recover` failed. The [`shifted` theorem](../lean/ResponseLength.lean) explains the consequence. With length one on an empty GET response carrying status 205, the framing step takes the first byte of the next message. A later content check can reject the response, but it cannot undo that read.

**Where the length proof stops.** This model starts immediately before the optional last Content-Length field. It assumes correct earlier fields, status and method correlation, and no competing framing field. The scanner uses [previously extracted arithmetic](../lean/DecimalBytes.lean). The live libraries use their own formatters and readers. Their correspondence to this byte model is tested at [12 sizes across seven servers](../comparison/boundary#two-ways-to-send-an-empty-205). The [complete field model](RESPONSE-FIELDS.md) now starts just after the status line and recovers the length from the ordered field section. The live formatting loops and socket writes remain outside the proof.

Before writing that length the library also has to reserve a slot and enough bytes for the line. [What if the application already supplied 98 fields?](SECTIONS.md#how-many-fields-can-a-handler-return)

## When can the client report success?

In the [production comparison](../comparison/boundary#two-ways-to-send-an-empty-205), Node framed a 205 with a zero chunk. The other six applications sent a zero length. In both cases the application receives zero content bytes. The client has to wait for **different numbers of framing bytes**.

```mermaid
flowchart LR
    H["GET response · 205"] -->|Length 0| P["Report success"]
    H -->|Chunked| Z["Read 0 + CRLF"]
    Z --> T["Read final CRLF"]
    T --> P
    Z -->|EOF here| R["Reject incomplete response"]
    P --> G["Read next GET response"]
```

The [TLA+ model](../tla/ResetPipeline.tla) separates receiving bytes from reporting success. We let a faulty client report success after the three bytes `0\r\n`, then continue reading. With only ordering, final outcome and progress checks, TLC accepted all 174 reachable states. One state recorded **both a published 205 and a subsequent rejection**. Checking the final error alone missed the earlier success.

The added invariant, `CompleteBeforePublish`, says that the client must consume the full framing before publishing the result. TLC now finds the following trace.

```text
Origin sends     0 CR LF
Proxy forwards   0 CR LF
Client consumes  0 CR LF
Client reports   205       ← two bytes still missing
```

The [checker](../tla/check-reset.py) extracts all five premature EOF offsets from the correct model. It finds the observed chunked 205 in a real Node response stream and closes the replay socket at each offset. Each native client must return the preceding HEAD and GET results, report failure, and withhold the 205 and following GET. All 15 checks passed. [Model bounds, fairness and controls](../tla#when-may-a-client-publish-an-empty-response) explain the scope.

## Reproduce the evidence

From the repository root with the [pinned toolchains](../docs/guide.md#toolchains), run the following.

```sh
source env.sh
python evidence/check-outbound.py
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
python evidence/check-native-grant.py --outbound
(cd tests/library/blood && blood check && blood lint && blood build -o checks)
python -m tests.library.handlers
```

The Lean checks reject changing the HEAD result in CIL and omitting the 205 length in Blood IR. The [socket test](../tests/library/handlers.py) covers 501 status values from 100 through 600, two methods and two buffer sizes. Per library, **1,594** accepted cases preserve a second reply and **410** rejected cases produce a single 500 and close. The handler adds a marker so that an intentional 500 cannot be confused with a rejection. The sweep checks framing only. It makes no claim that every status is semantically appropriate for every request.

For the [cross-server client replay](../comparison/boundary#reproduce-the-run), build all three protocol fixtures. Run `python tla/check-reset.py --replay` for the [TLC checks and EOF controls](../tla#when-may-a-client-publish-an-empty-response).

## Does combining writes change the message?

For a response supplied as memory, the [.NET writer](../src/csharp/Application.cs) stages the validated header block in a [pooled buffer](../src/csharp/ResponseBuffer.cs). A nonempty fixed body can share its write when it fits. A larger one stays in handler memory. For chunked delivery the writer stages the terminal chunk and trailer block before the head in memory, then sends the head, body and terminal block in wire order.

[BodyWrite.lean](../lean/BodyWrite.lean) recognizes the compiled selection helper under restricted CIL semantics. It checks suppression, the capacity comparison and separation of nonempty chunked content. For completed fixed responses the modeled reader preserves any following bytes. A strict inequality still delivers the right bytes, but fails the exact-fit performance requirement. The checker changes that branch and requires Lean to reject it.

The proof assumes successful writes and does not verify pool ownership. [WriteLifetime.cs](../tests/library/csharp/WriteLifetime.cs) holds individual writes pending and injects failure or cancellation. It checks that the slice remains stable until completion and no further writes follow a failure. Run `dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll write-lifetime` after building the test program. See the [measured allocation and CPU costs](../bench/csharp/response).

## Who owns the body during a write?

The [C# callback](../src/csharp/Http11#writing-a-response) fills the final span after the envelope is valid. For a fixed response, the first write includes the head and generated content. With negotiated trailers, the first write ends after the data and a second write sends the staged terminator and trailers. A generation failure before commitment can still produce a single 500. A failed transport write must never append a second status line. The compiled selection theorem above covers the existing memory path. The [callback checks](../tests/library/csharp/ResponseWriterChecks.cs) and [suspended transport](../tests/library/csharp/WriteLifetime.cs) exercise this additional path.

The [Blood writer](../src/blood/application.blood) coalesces the body and any trailer suffix when they fit in the existing head buffer. Otherwise [transmit_pair](../src/blood/transport.blood) offers the head and borrowed body together. A separate send finishes any trailer suffix. The [Rattle writer](../src/rattle/src/lib.rs) offers all three slices together. A streaming producer can supply one chunk at a time. In that case Rattle groups the size line, payload and CRLF, and holds the terminal chunk until the producer finishes.

Suppose an 81-byte head precedes the payload and the first send accepts 4,014,080 bytes. The first **4,013,999 body bytes** have already gone out. Restarting at body offset zero duplicates them. A send stopping at byte 80 instead leaves one head byte and the whole body.

[VectoredWrite.lean](../lean/VectoredWrite.lean) proves that the pending slices equal the unsent suffix after any sequence of reported partial writes. It also proves that restarting the body after crossing the boundary duplicates bytes. This assumes ordered prefix writes and representable offsets. The theorem covers the offset model. The Blood compiler, socket implementation, deadlines and eventual completion remain outside it.

## When is the last slice finished?

A producer writes `abc` as one chunk. The transport accepts four bytes, then one, then three. Here is the cursor before and after each return.

| Bytes accepted so far | Size line | Data | Ending | Next unsent byte |
| ---: | --- | --- | --- | --- |
| 0 | `3\r\n` | `abc` | `\r\n` | `3` |
| 4 | | `bc` | `\r\n` | `b` |
| 5 | | `c` | `\r\n` | `c` |
| 8 | | | | None |

The [slice model](../lean/VectoredWrite.lean) proves that advancing any list of buffers by a reported count leaves exactly the unsent suffix. Repeating that operation preserves every byte and its order. A positive, bounded count reduces the remaining length. An interruption leaves the cursor alone. A successful return of zero with bytes pending must stop this writer.

**Can the correct bytes still leave the writer stuck?** Change `n < length` to `n ≤ length` in the model. At eight bytes the last slice stays on the list with length zero. Concatenating the slices still yields the empty string. Even the theorem about delivery *if the list empties* still holds. But a loop that tests the list now asks for another write and can interpret a zero return as failure. The [portable negative control](../conformance/check.py) requires Lean to reject exactly the `drained` claim. Run `python conformance/check.py --lean`.

A fixed response with no payload needs only its head. An empty chunked response can still owe `0\r\nX-End: ok\r\n\r\n` before the next status line. The `headOnly` theorem proves the single write preserves the byte sequence including an arbitrary successor exactly when both remaining slices are empty. The [trailer checks](../tests/library/response_trailers.py) exercise empty payloads on the real servers.

The [native Rattle checks](../src/rattle/checks/server_handoff.rs) force every positive first-write length for three example vectors, plus interruptions, zero returns and late success. They test both output and dispatch of a pipelined successor. [Measured socket calls](../bench/rattle) check whether the Linux transport actually gathered the slices. Lean assumes the reported prefix is accurate. The model does not establish compiled equivalence, scheduling fairness or kernel behavior.

## What if a producer suspends?

Consider a length of three and application writes of one and two bytes. If the first operation is pending, the producer still owes the transport a stable byte. Neither the return of the handler nor the beginning of the next write proves delivery. The server waits for the transport operation to complete before updating the remaining count.

| Event | Fixed length | Chunked |
| --- | --- | --- |
| Empty write | No change | No frame |
| Successful nonempty write | Subtract the count after checking it fits | Emit size, data and CRLF. Check the same budget when a length was promised. |
| Producer completes | Require zero remaining | Require any promised length to be satisfied, then send the zero chunk and trailer section |
| Failure after commitment | Close. Never dispatch a successor. | Close without manufacturing a terminator or another status. |

[RFC 9112 §§6.3 and 8](https://www.rfc-editor.org/rfc/rfc9112#section-8) require a complete message boundary. The project additionally forbids overlapping writes, treats each nonempty streaming write as one chunk in the chunked path, and closes on a producer error even if the declared bytes have already been sent. A complete fixed-length response can already be visible to the client. Closing cannot retract those bytes.

[StreamLength](../lean/StreamLength.lean) expresses the obligation for any implementation of a single debit. The independent oracle adds all write lengths. For any finite sequence of successful writes, the remaining count is zero exactly when the sum equals the declaration. Splitting a write cannot change the result. A weaker contract requiring only that no debit overflow permits two one-byte writes for a three-byte declaration.

[The CIL adapter](../lean/StreamLengthIL.lean) recognizes the entire compiled .NET 11 debit method. It models signed comparison and subtraction on nonnegative Int64 arguments, extending the arithmetic to natural numbers. A changed branch rejecting equality fails [the check](../evidence/check-stream-length.py). This covers one helper. Call order, cancellation, write lifetime and socket behavior remain outside the theorem. [The public API tests](../tests/library/csharp/AsyncResponseChecks.cs) hold transport writes pending across cancellation, abandonment and attempted overlap. [The portable profiles](../conformance) exercise the bytes and successor over TCP.

## Can a failed writer recover?

Consider a response with a length of two. The producer writes `a`, tries to write `bc`, ignores the error, then writes `b`. An implementation that merely rejects the middle call could still produce exactly two bytes. Under our application contract, the first failure ends permission to write. The library cannot assume the caller inspected the error.

```mermaid
stateDiagram-v2
    [*] --> TwoLeft
    TwoLeft --> OneLeft: write a
    OneLeft --> Complete: write b successfully
    OneLeft --> Failed: attempt bc
    Failed --> Failed: retry b
    Failed --> Closed: producer returns
    Complete --> Finish: producer succeeds
    Complete --> Closed: producer fails
    Finish --> ReuseCheck: terminal framing succeeds
    Finish --> Closed: output fails
```

[StreamCommit](../lean/StreamCommit.lean) compares the transition loop with an independent sum of completed writes. Any failure invalidates the sum. For any sequence and any initial length, successful producer completion requires no failure and an exact total if a length was promised. A write exceeding the remaining budget fails permanently for every possible suffix. The server still has to finish framing and check persistence before it can reuse the connection.

A second example tests the relationship between the API and the wire. A handler promises three bytes and supplies a trailer. After negotiation the header contains Transfer-Encoding and no Content-Length. The promise still belongs to the application. If the handler stops after one byte, sending the zero chunk would make that short reply look complete to the peer. The [tail-short case](../conformance/cases.json) expects this entire body before EOF.

```text
1\r\na\r\n
```

| Layer | Evidence | Where the argument stops |
| --- | --- | --- |
| Native Rattle | [stream_fits](../src/rattle/outbound/src/lib.rt) allows a segment exactly when its count fits. The compiler rejected both excluding equality and admitting oversize. Lean rejected removing the acceptance clause. | The transport call and later subtraction remain in [the worker](../src/rattle/src/lib.rs). |
| Blood | [The IR match](../verification/ir/stream_fits.template) checks the unsigned comparison, argument order and return. The checker also locates the call in write_segment. Lean rejected replacing ≤ with <. | The [borrowed callback](../src/blood/response_stream.blood), offset handling and failure flag need their own implementation proof. |
| C# | [StreamLengthIL](../lean/StreamLengthIL.lean) includes both the check and subtraction. [Async transport tests](../tests/library/csharp/AsyncResponseChecks.cs) suspend actual writes. | The lock, leases, runtime and cancellation are outside this CIL theorem. |
| Another server | Replace [Candidate.step](../conformance/Adapter.lean) and prove its refinement. The kit derives the completion theorem for this transition. Run [the same eleven schedules](../conformance#streaming-server-adapter). | Supply evidence that a failed write is recorded and the modeled completion rule actually controls the connection. |

[StreamDecision](../lean/StreamDecision.lean) uses an explicit model of the subtraction after a successful write. [Reproduce the artifact checks](../tests/library#streaming-responses). These tests exercise handler output. Those handlers use buffered input. See [streaming server input](REQUEST-END.md) for each library’s reader.
