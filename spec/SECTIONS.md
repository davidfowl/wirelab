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
that the server will not process. The fixtures return 400 or 431 for
the tested failures before committing a response. An already committed
stream can only abort. [RFC 9112 §§5.2 and 7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1)
inform the rejection of obsolete folding and the chunk delimiter rules.
Our strict policy also excludes a lone LF in start and field lines even
where an RFC recipient has tolerance options.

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
