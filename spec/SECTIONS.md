# Field section limits and completion

The direct HTTP/1.1 endpoints apply the following resource policy independently
to each request head, response head, and trailer section. A head includes
its request or status line. A trailer section starts after the last chunk
line. Neither application payload nor read-buffer capacity enters the sum.

| Quantity | Accepted limit | Accounting rule |
| --- | ---: | --- |
| Content of one line | 8,192 octets | CRLF is extra |
| Field occurrences | 100 | Count repeats individually, before combining |
| Complete section | 65,536 octets | Count every CRLF, including the final blank line |

These numbers are local choices. [RFC 9110 §5.4](https://www.rfc-editor.org/rfc/rfc9110#section-5.4)
requires an appropriate 4xx for an oversized request field or field set
that the server will not process. A header or trailer section past 100
lines or 65,536 octets gets 431 from every server, as
[RFC 6585 §5](https://www.rfc-editor.org/rfc/rfc6585#section-5) describes. A single
field line past 8,192 octets gets 400. A longer request line has
[its own answers](START-LINES.md), 414 among them. The three once disagreed here, and the
fixture test accepted either code, so nothing showed it
([#109](https://github.com/davidfowl/wirelab/issues/109)). Both codes are sent
before committing a response. An already committed
stream can only abort. [RFC 9112 §§5.2 and 7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1)
inform the rejection of obsolete folding and the chunk delimiter rules.
Our strict policy also excludes a lone LF in start and field lines even
where an RFC recipient has tolerance options.

## How many fields can a handler return?

Suppose your handler returns 98 fields and a ten-byte representation. The server adds Date and Content-Length. That fits the 100-field limit exactly. Now send the same request as the last request allowed on the connection. The server adds `Connection: close`. The same handler output would now require 101 fields.

```mermaid
flowchart LR
    A["98 handler fields"] --> D["99 with Date"]
    D --> L["100 with Content-Length"]
    L -->|Reuse| OK["Write the response"]
    L -->|Close| C["101 with Connection"]
    C --> E["Discard staged head · send 500 · close"]
```

[RFC 9110 §5.4](https://www.rfc-editor.org/rfc/rfc9110#section-5.4) sets no universal field count. Our library applies its own limit to **every occurrence on the wire**. It reserves Date, adds Connection for closure, and accounts for [the response plan](OUTBOUND.md) before accepting handler fields. HEAD suppresses content but still uses a length slot when advertising the GET size.

| Final response | Generated fields on a reusable connection | Handler slots on reuse | Handler slots on close |
| --- | --- | ---: | ---: |
| 200 to GET or HEAD with length | Date, Content-Length | 98 | 97 |
| GET 200 with [negotiated trailers](RESPONSE-TRAILERS.md#two-limits-on-the-same-name) | Date, Transfer-Encoding, Trailer | 97 | 96 |
| Empty 205 | Date, Content-Length | 98 | 97 |
| 204 or 304 | Date | 99 | 98 |

The server decides to close if the peer requests closure or the configured request quota runs out. In both cases the handler gets the same budget. Other servers can make different choices. [Closing a GET changed the count by −1, 0 or +1 in our comparison](../comparison/boundary#does-closing-a-connection-cost-a-field).

### Reconstruct an exact fit

For a reusable 200 with ten bytes of content, the status line takes 17 bytes, Date takes 37, `Content-Length: 10` takes 20 and the final CRLF takes 2. That leaves **65,460 bytes for 98 fields**. We used repeated `X-Pad` fields and measured every delimiter.

| Part | Wire bytes |
| --- | ---: |
| 90 short fields of 10 bytes each | 900 |
| Seven full lines of 8,192 bytes plus CRLF | 57,358 |
| Last field including CRLF | 7,202 |
| Status, generated fields and blank line | 76 |
| **Total** | **65,536** |

The last field has room to grow within its line limit. Add one byte and the section alone exceeds its limit. The [test](../tests/library/response_limits.py) requires a single empty 500 followed by EOF. Even a prefix of the proposed 200 or a single custom field fails the check. The libraries can provide this guarantee because the buffered writer validates the head before its first write. This recovery is unavailable once streaming output has begun.

### Which parts are proved?

* [Native Rattle](../src/rattle/outbound/src/lib.rt) checks four clauses for the available slots. Both returning an extra slot and needlessly losing one fail the proof.
* [Lean](../lean/ResponseBudget.lean) derives the count from the list of generated fields and proves those clauses select exactly one answer. It recognizes the complete 13-byte Release CIL method. The [extractor](../verification/outbound.py) matches the [Blood IR template](../verification/ir/response_capacity.template) and Lean checks its arithmetic, including the precondition for unsigned subtraction. Forgetting Date in CIL or Content-Length in Blood IR breaks agreement.
* `ResponseBudget.exact` proves that for any list of application field widths, the writer’s count, line and total checks agree with the [incremental receiver](../lean/Sections.lean). The budget result tolerates any permutation of those widths. This says nothing about whether a field may be reordered semantically. `ResponseBudget.accepted` connects a successful budget to [the final length field and untouched suffix](OUTBOUND.md#from-decimal-digits-to-the-next-response).

The budget theorem takes widths as inputs. The [next proof](RESPONSE-FIELDS.md) derives them from the serialized names and values and checks order separately. It still assumes the modeled generated fields and a valid response plan. Each implementation still has to validate field syntax, call the helpers correctly and write the bytes. The [C#](../src/csharp/Application.cs), [Blood](../src/blood/application.blood) and [Rattle](../src/rattle/src/lib.rs) callers have socket evidence for those steps.

Each library passed **288 cases**. We crossed GET and HEAD, four statuses, three connection decisions, four ways to fill the budget and three positions around the limit. All nine writer–reader pairs also passed eight captured pipelines each with exactly 100 fields and 65,536 head bytes. Each reader had to return the body appropriate to the method and then the exact next response. The [reproduction instructions](../tests/library#response-field-limits) separate writer checks from client replays. With [the native build and toolchains](../evidence/NATIVE.md), run the proofs and deliberate mutations from the project root.

```sh
source env.sh
python evidence/check-native-grant.py --outbound
python evidence/check-outbound.py
```

## What a zero chunk tells us

[Go TestBodyReadBadTrailer](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer_test.go#L19-L43)
checks that a read can still fail after payload delivery. The lesson for
our staged clients is to delay publication until the entire trailer
section succeeds. For servers, a false completion could let bytes after
the limit become another request. This is a defensive obligation related
to [CVE-2023-46589](https://www.cve.org/CVERecord?id=CVE-2023-46589).
The RFC supplies delimiter semantics. Our policy supplies exact budgets,
refusal on excess, and a requirement to retire the connection.

## Evidence

The [Lean model](../lean/Sections.lean) consumes a list of field widths
and remaining byte and slot budgets. Sections.exactCharge proves the
incremental result agrees with a separate sum and count. Sections.noRecovery
proves every extension of an over-budget list fails. Sections.splitAtLine
covers splits between whole fields. The [AnTT model](../antt/src/Lib.antt)
proves exact byte capacity succeeds and a one-byte deficit fails for any
sequence of field widths. It abstracts away line and count limits.

Run `python evidence/control.py` and `bash evidence/check-antt.sh`.
The controls change the final debit from two to one or leave the count
unchanged. Run `python -m tests.framing.section_checks` after building. The test checks
three values around seven boundaries, six malformed line cases and four
Connection list cases (15, 16 or 17 empty members and an invalid token), per
client and server. [The 31 cases](../evidence/section-live.log) require a valid first message to preserve the next response.
A refused server request must close without dispatching the next one.
A failed staged first reply must publish neither response.

These tests exercise the [C#](../src/csharp/Server.cs),
[Blood](../src/blood/server.blood) and [Rattle](../src/rattle/src/message.rs)
readers. The proofs assume correct field widths, initial budgets and
complete CRLF detection. They do not model allocations, timeout behavior,
every raw read schedule, or the compiler's implementation of each loop.

## From line decisions to a complete field section

A section ending with the bytes CR LF requires two bytes of budget
even if it contains no fields. [SectionWire.exact](../lean/SectionWire.lean)
proves a two-way statement about the model. Parsing succeeds with
exactly the claimed raw lines and tail if and only if the input is
their encoding followed by that tail, every line is nonempty and
legal, and the independent aggregate budget holds. The parser subtracts
each line as it goes. The specification sums lengths and counts CRLFs.

[FieldWire.exact](../lean/FieldWire.lean) adds the token grammar of
[RFC 9110 §5.6.2](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.2)
and the colon rule in [RFC 9112 §5](https://www.rfc-editor.org/rfc/rfc9112#section-5).
It operates on ordered pairs of raw byte strings. A name must be
nonempty. The first colon ends the name. Further colons are value bytes.
The raw representation preserves name case, leading and trailing optional
whitespace, duplicate occurrences and their order. Semantic handling of
Host, field combination, prohibited trailers and normalization happens
after this layer. The theorem concerns raw framing and syntax.

[JointSection.fields](../lean/JointSection.lean) instantiates the
equivalence with three line decision functions using the Rattle
contract, Blood LLVM tables and C# bytecode model. The section loop and
field tokenizer are Lean definitions. A caller must give them the
correct start offset and remaining budget. Their correspondence to the
three production-language loops remains open.

[Local listener tests](../evidence/field-live.log) put all 256 possible
bytes in three positions, both in the head and in trailers. They also
include empty values, folding, repeats, additional colons, and spaces
before the colon. Each listener accepted 383 and rejected 395 in each
location. Success required the next request to return the expected
body. Failure required a 400, closure and no next response.

Run from the project root after the native build.

```sh
source env.sh
bash evidence/check-joint.sh
RATTLE_EXE=src/rattle/bazel-bin/wire python -m tests.server.field_wire_checks
```

[Two changed parsers](../evidence/combined-proof.log) permit a space in
a name or a one-byte budget for the final CRLF. Both break equivalence.
Lean separately reduces concrete witnesses under the changed rules to
show that the resulting behavior actually differs.
