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

[RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) gives HEAD, 204 and 304 priority over length fields. [RFC 9110 §8.6](https://www.rfc-editor.org/rfc/rfc9110#section-8.6) separately constrains **whether a sender may write the field**. Our application API makes the following choices for buffered final responses. CONNECT and protocol switches have [separate ownership rules](HANDOFF.md).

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

The decision has four outcomes. Reject the handler response before sending it, omit both length and content, write only length, or write both. All three writers use that decision for the head and body. Invalid final statuses and forbidden content produce an empty 500 and close under local policy. An application can itself choose a valid 500, which may permit reuse.

| Evidence | What was checked | Assumptions |
| --- | --- | --- |
| [Native Rattle](../src/rattle/outbound/src/lib.rt) | The total function meets 14 postconditions. The [Bazel audit](../evidence/check-rattle-plan.py) traces the component through the library to the three application verdicts. | The [caller](../src/rattle/src/lib.rs) supplies the right inputs and uses the returned code correctly. |
| [Blood](../src/blood/application.blood) | The [extractor](../verification/outbound.py) matches the complete unoptimized [LLVM helper](../verification/ir/response_plan.template) and checks for its call in the encoder. Lean checks the unsigned comparisons and results. | Matching a call does not establish execution on every path. Optimization, storage and writes remain trusted. |
| [.NET 11](../src/csharp/Application.cs) | The [inspector](../verification/inspect/Program.cs) checks the signature and enum. Lean recognizes all 63 CIL bytes, including signed status comparisons, and checks the resulting decision. | This is a restricted instruction model. The async caller, JIT, runtime and transport remain outside it. |

[Outbound.boundary](../lean/OutboundIL.lean) connects these results to the [reader policy](../lean/Policy.lean). Given a result satisfying the translated Rattle clauses, the two extracted decisions agree. For accepted output, if the head accurately encodes the selected length and the method and status are correlated correctly, reading the modeled body leaves every following byte untouched. This holds for arbitrary finite bodies and suffixes. The proof starts after the head. It assumes correct header serialization, field parsing and successful I/O.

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

[Compare HEAD and 304 responses across seven servers](../comparison/boundary#when-a-length-does-not-count-body-bytes)
