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

## When does a handler send trailers?

Take the same handler, content and connection. Change only the first request. These are two valid HTTP/1.1 requests.

```http
GET /control/tails/body HTTP/1.1
Host: example.test
Connection: TE
TE: trailers

```

```http
GET /control/tails/body HTTP/1.1
Host: example.test

```

**Should the second response also carry the note?** [RFC 9112 §7.4](https://www.rfc-editor.org/rfc/rfc9112#section-7.4) makes chunked coding acceptable in both cases. [TE](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.4) describes the immediate peer's willingness to preserve trailers. The sender of TE must nominate it in Connection. Absence of the offer leaves delivery uncertain. A server can still send dispensable metadata.

The [seven-server experiment](../comparison/boundary#can-the-server-send-response-trailers) produced three answers. The Go, Node and nginx handlers sent the note both times. The ASP.NET Core handler used a fixed length both times because the Kestrel HTTP/1.1 response trailer API reported no support. Our [buffered handlers](../examples#optional-response-trailers) sent it only on the first request. All seven delivered `abc` and the next response. A test for correct body bytes alone would have missed the entire difference.

### Our choice

The application supplies **optional** fields. The writer owns the framing. In the first example it replaces `Content-Length: 3` with `Transfer-Encoding: chunked` and `Trailer: X-Note`. The second response ends immediately after the three bytes `abc`. We never move an omitted value into the initial headers.

```mermaid
flowchart TD
    A["Validate status, content and supplied metadata"] --> B{"Valid?"}
    B -->|No| X["Empty 500 and close"]
    B -->|Yes| C{"Ordinary content plan?"}
    C -->|No| H["HEAD, 204, 205 or 304 rules"]
    C -->|Yes| D{"Connection names TE, TE offers trailers and handler supplies fields?"}
    D -->|No| F["Content-Length and content"]
    D -->|Yes| G["Chunked and Trailer declaration"]
    H --> V{"Generated head fits?"}
    F --> V
    G --> V
    V -->|No| X
    V -->|Yes| W["Commit selected response"]
```

An empty GET 200 still qualifies. Its first chunk is the last chunk. A HEAD response with the same selected representation cannot send even that zero line. We choose a zero length for an empty 205. The [body plan](OUTBOUND.md) rejects a nonempty 204, 205 or 304 before the writer chooses framing. Switching protocols and CONNECT have their own [handoff](HANDOFF.md).

### Which request made the offer?

Suppose an application supplies a note on every GET. A writer caches the first offer on the connection. When both requests offer trailers or neither does, this mistake is invisible.

```mermaid
sequenceDiagram
    participant C as Client
    participant P as Relay
    participant S as Origin
    C->>P: GET A, offers trailers
    P->>S: GET A, relay offers trailers
    C->>P: GET B, no offer
    P->>S: GET B, no offer
    S-->>P: A, abc and a note
    P-->>C: A, abc and a note
    S-->>P: B, empty with an unexpected note
    P-->>C: B, empty after relay omits the note
```

The client gets exactly the expected result in this trace. The relay hid the origin's mistake. Reverse the offers and the origin omits the second note even though the relay asked for it. Checking that the relay preserves every promised field still passes because the origin never supplied that field.

The [TLA+ model](../tla#can-the-second-get-inherit-the-first-offer) needs an invariant at the origin. Under our conditional policy, the note in response **i** must match the offer forwarded for request **i**. This catches both changes. [Replay all four pairs](../comparison/boundary#can-an-offer-carry-over-to-the-next-get) to compare actual origins, including handlers with a different policy.

### Two limits on the same name

Suppose a handler supplies `X-Note: red`, `X-Tag: one` and `x-note: blue`. Both example fields allow a list of labels, with repeated occurrences in trailers. Neither permits merging trailers into headers. The first spelling wins in the declaration. Every occurrence survives in the trailer section.

```text
Trailer: X-Note, X-Tag\r\n
\r\n
0\r\n
X-Note: red\r\n
X-Tag: one\r\n
x-note: blue\r\n
\r\n
```

| What has to fit | How to count |
| --- | --- |
| Individual trailer | An empty value leaves 8,190 bytes for a name. The writer always adds a colon and a space. |
| One declaration | `Trailer: ` takes nine bytes. All distinct names and the comma-space separators share the remaining **8,183**. A single 8,184-byte name passes the previous check and fails here. |
| Response head | Date, Transfer-Encoding and Trailer leave 97 handler slots. Connection on close leaves 96. All bytes through the empty line must fit in 65,536. |
| Trailer section | A fresh budget of 100 occurrences and 65,536 bytes includes the last empty line. The preceding zero line belongs to chunk framing. |

These [limits](SECTIONS.md) are local. We validate supplied trailers and their declaration even when the offer is missing, so a handler cannot accidentally depend on the peer to hide invalid metadata. We charge the generated head only for fields actually sent.

[RFC 9110 §6.5.1](https://www.rfc-editor.org/rfc/rfc9110#section-6.5.1) requires the sender to know the field definition permits trailers. Our API accepts token names starting with `X-` and at least one more character, plus `Content-Digest`, `Repr-Digest` and `Server-Timing`. Values may contain horizontal tabs and printable ASCII. This is a syntax and name filter. The application must know its extension's definition, supply meaningful values and tolerate their loss. A prefix alone cannot establish any of those properties.

A comma in a field name would make two different sets of names produce the same declaration. [See the Lean witness and the one-byte mutation](DECLARATIONS.md) that passed all the earlier envelope checks.

### What did we prove about sending?

| Link in the argument | Evidence | Remaining assumption |
| --- | --- | --- |
| Choose chunked delivery | Six [native Rattle clauses](../src/rattle/outbound/src/lib.rt) constrain every input to the trailer decision. [Lean](../lean/TrailerGate.lean) derives eligibility independently from method, status and three flags, proves uniqueness and checks agreement with the complete C# helper's Release CIL and the matched Blood IR. | The caller supplies the correct body plan and [parsed negotiation flags](TRAILERS.md#negotiating-trailer-delivery). The compiled checks model a restricted instruction set and trust extraction. |
| Construct both sections | [TrailerEnvelope](../lean/TrailerEnvelope.lean) proves that the selected names cover the supplied names exactly once ignoring ASCII case, derives the 8,183-byte bound and relates both section budgets to the receiver. | The budget calculation assumes the displayed wire format. |
| Read the declared names | [TrailerNames](DECLARATIONS.md) recovers the first spelling and position of each name from the serialized head and preserves the suffix. It also relates separate Trailer lines to a single list. | Names must be valid tokens. The compiled loops that create the declaration still need verification. |
| Find the next response | Given the selected chunked plan and the canonical encoding after the status line, `roundTrip` recovers the two normalized lists, content and exact unread suffix for every partition, including empty content. | The status, request correlation and framing classification are supplied. The model assumes structurally safe fields. It does not prove the transport or runtime. |

[C#](../src/csharp/Application.cs) and [Rattle](../src/rattle/src/lib.rs) stage the head and final bytes around the handler's original body. [Blood](../src/blood/application.blood) constructs one output buffer. A correct decision alone cannot establish that a writer validates before committing the first byte.

The [native controls](../evidence/check-native-grant.py) ignore the Connection option or accept the length-only plan. Rattle rejects both. The [Lean checks](../evidence/check-outbound.py) change the CIL and Blood plan comparisons independently. They also remove the extra slot from the modeled head budget. The decision still passes that last mutation. The count theorem fails.

The [live checks](../tests/library/response_trailers.py) make 976 calls per library. Each produced 502 chunked responses, 92 fixed-length or bodyless responses and 382 refusals. They cover every final status from 200 through 599, hexadecimal size transitions, duplicate names, independent limits and the bytes following the response. For a refused response the only permitted result is one empty 500 and EOF.

## How the reader checks evolved

1. **Keep the section boundary.** [Lean](../lean/ResponseSections.lean) proves in `ambiguous` that moving any nonempty trailer list into the initial list preserves the flattened values, content and unread suffix. The [mutation check](../evidence/check-trailer-observation.py) makes exactly that change. Segmentation and EOF proofs still pass. The new `complete` theorem fails.
2. **Check the whole modeled stream.** Starting after a validated status line with chunked framing already selected, `complete` recovers both normalized lists in order, concatenated content and the exact suffix for every partition of the canonical encoding. `everyCut` withholds the result at every strict prefix, including cuts inside the initial fields. The model uses a retrying buffer and a step budget of one more than the number of nonempty chunks for the successful round trip.
3. **Put a relay between the endpoints.** [TLC](../tla#can-a-relay-change-which-fields-arrive) accepted a merging client in all 391 reachable states with a check for all values in order. Requiring both lists separately catches it. We converted the distinct terminal streams into eight [client regressions](../tla/check-trailer-relay.py) per language.
4. **Check the binaries.** The [134-byte fixture](../tests/client/sections.py) uses three trailer occurrences, mixed case, a comma, a colon and an empty value. Each client withheld all 133 nonempty incomplete prefixes and passed 135 two-write schedules with a following 204. TCP may combine writes. [Production captures](../comparison/boundary#can-the-server-send-response-trailers) add real response formats and a different successor.

## What connects this to each language?

| Reader | Where the two lists come from | What remains open |
| --- | --- | --- |
| [Native Rattle](../src/rattle/src/client.rs) | [The body reader](../src/rattle/src/message.rs) now returns content and trailers together. The existing body-only caller delegates to it. The [native 205 decision](../src/rattle/reset/src/lib.rt) still runs before publication. | The native decision covers content length for 205. It cannot prove that the caller places each field in the correct list. |
| [Blood](../src/blood/exchange.blood) | The fixture publishes the [initial collection](../src/blood/head.blood) separately from the [trailer bytes](../src/blood/request.blood) after body completion. | Lean checks the extracted lowercase helper on all 256 inputs. The checker locates its calls. It does not verify the buffering loops. |
| [.NET 11 C#](../src/csharp/FixtureExchange.cs) | The client retains the [trailer array](../src/csharp/Trailers.cs) returned by the body pump and writes it separately from the final headers. | The compiled publication guard and dispatch checks address status, body size and request association. They do not establish the mapping of the two arrays. |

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

For the writer tests, [build the library fixtures](../tests/library) and run

```sh
python -m tests.library.response_trailers
python evidence/check-outbound.py
python evidence/check-native-grant.py --outbound
```

The [seven-server command with client replay](../comparison/boundary#reproduce-the-run) exercises both requests with empty and nonempty content on every server.
