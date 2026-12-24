[Specification guide](README.md) / [Trailer delivery](TRAILERS.md) / **Response trailers**

# Where did the second value come from?

Go, Node and nginx each sent a response like this one. We have omitted unrelated fields and shown the line endings. The two requests were already on the connection.

```text
HTTP/1.1 200 OK\r\n
Transfer-Encoding: chunked\r\n
Trailer: X-Note\r\n
X-Note: start\r\n
\r\n
3\r\n
abc\r\n
0\r\n
X-Note: end\r\n
\r\n
HTTP/1.1 200 OK\r\n
```

A client reports status 200, content `abc`, both values in order and the correct next response. **Can it still be wrong?**

| What the application sees | Initial X-Note | Trailing X-Note | All values in order | Next response |
| --- | --- | --- | --- | --- |
| Two sections | `start` | `end` | `start, end` | 200 |
| Merged into headers | `start`, `end` | absent | `start, end` | 200 |

The last two columns cannot distinguish the readers. The application that asks which value arrived **after** the content gets different answers. Even a perfect round trip for a single list of values misses that distinction.

## What HTTP requires

[RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) gives the zero chunk and the final empty line different jobs. The zero chunk ends the content. The empty line ends the trailer section. Even when we removed the three bytes of content, the servers still sent `0\r\nX-Note: end\r\n\r\n`.

[RFC 9110 §6.5.1](https://www.rfc-editor.org/rfc/rfc9110#section-6.5.1) permits retaining trailers separately or discarding them. A recipient may merge a trailer into headers only when that field's definition explicitly permits it and explains how. Our example defines X-Note as optional metadata with no merge rule. The buffered reader preserves every accepted occurrence in its original section.

[`Trailer: X-Note`](https://www.rfc-editor.org/rfc/rfc9110#section-6.6.2) announces a possible field. It cannot establish that the field arrived. A relay may remove dispensable trailers. We therefore test the same declaration with and without the trailing value.

```mermaid
flowchart LR
    A["Initial X-Note = start"] --> B["Content ends at 0 + CRLF"]
    B --> C["X-Note = end"]
    B --> D["No trailer forwarded"]
    C --> E["Final CRLF"]
    D --> E
    C --> F["EOF after CR"]
    F --> G["Reject without publishing"]
    E --> H["Publish separate lists"]
    H --> I["Read next response"]
```

Withholding all results until completion is a **buffered client policy**. Streaming consumers may already have received bytes when the connection fails.

## How the checks evolved

1. **Keep the section boundary.** [Lean](../lean/ResponseSections.lean) proves in `ambiguous` that moving any nonempty trailer list into the initial list preserves the flattened values, content and unread suffix. The [mutation check](../evidence/check-trailer-observation.py) makes exactly that change. Segmentation and EOF proofs still pass. The new `complete` theorem fails.
2. **Check the whole modeled stream.** Starting after a validated status line with chunked framing already selected, `complete` recovers both normalized lists in order, concatenated content and the exact suffix for every partition of the canonical encoding. `everyCut` withholds the result at every strict prefix, including cuts inside the initial fields. The model uses a retrying buffer and a step budget of one more than the number of nonempty chunks for the successful round trip.
3. **Put a relay between the endpoints.** [TLC](../tla#can-a-relay-change-which-fields-arrive) accepted a merging client in all 391 reachable states with a check for all values in order. Requiring both lists separately catches it. We converted the distinct terminal streams into eight [client regressions](../tla/check-trailer-relay.py) per language.
4. **Check the binaries.** The [134-byte fixture](../tests/client/sections.py) uses three trailer occurrences, mixed case, a comma, a colon and an empty value. Each client withheld all 133 nonempty incomplete prefixes and passed 135 two-write schedules with a following 204. TCP may combine writes. [Production captures](../comparison/boundary#can-the-server-send-response-trailers) add real response formats and a different successor.

## What connects this to each language?

| Reader | Where the two lists come from | What remains open |
| --- | --- | --- |
| [Native Rattle](../src/rattle/src/client.rs) | [The body reader](../src/rattle/src/message.rs) now returns content and trailers together. The existing body-only caller delegates to it. The [native 205 decision](../src/rattle/reset/src/lib.rt) still runs before publication. | The native decision covers content length for 205. It cannot prove that the caller places each field in the correct list. |
| [Blood](../src/blood/exchange.blood) | The fixture publishes the [initial collection](../src/blood/head.blood) separately from the [trailer bytes](../src/blood/request.blood) after body completion. | Lean checks the extracted lowercase helper on all 256 inputs. The checker locates its calls. It does not verify the buffering loops. |
| [.NET 11 C#](../src/csharp/Response.cs) | The client retains the [trailer array](../src/csharp/Trailers.cs) returned by the body pump and writes it separately from the final headers. | The compiled publication guard and dispatch checks address status, body size and request association. They do not establish the mapping of the two arrays. |

These results concern the buffered reader. The Lean theorem assumes structurally safe names and values, canonical chunk sizes and valid framing selection. It does not cover resource limits, arbitrary chunk extensions, every field's semantics or transport behavior. The model proof and socket tests have different scopes.

## Reproduce it

[Build the protocol fixtures](../comparison/boundary#reproduce-the-run) and provision [TLC](../tla). From the repository root run

```sh
source env.sh
export RATTLE_EXE=src/rattle/bazel-bin/wire
python evidence/check-trailer-observation.py
python tla/check-trailer-relay.py --replay
python -m tests.client.sections
```

For the live comparison, use the [seven-server command with client replay](../comparison/boundary#reproduce-the-run). The two response trailer cases currently run on the four production engines. Our buffered server handlers still select fixed-length responses.
