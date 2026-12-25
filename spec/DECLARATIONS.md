[Specification guide](README.md) / [Response trailers](RESPONSE-TRAILERS.md) / **Declared names**

# What does the comma separate?

Consider a response with these initial fields and trailers. The first line tells a reader what to expect. The last three tell it what arrived.

```text
Trailer: X-Zone, X-Note\r\n
\r\n
3\r\n
abc\r\n
0\r\n
X-Zone: west\r\n
X-Note: red, blue\r\n
x-zone: east\r\n
\r\n
```

There are **two declared names**, **three field occurrences** and **one X-Note value on the wire**. The first comma separates names. The second belongs to a field value. The HTTP library keeps that value together for the application.

[Go sent a different sequence](../comparison/boundary#what-does-the-comma-separate). Its handler declared the names on separate lines. Its first trailing field was X-Note, followed by both X-Zone entries. Would a test that requires the exact bytes above be a good HTTP conformance test?

## Three different ordering rules

| Observation | What a reader can rely on | Rule |
| --- | --- | --- |
| Two `Trailer` lines | Read the name lists in field order. One line with a comma between the two values conveys the same names. | [RFC 9110 §§5.2–5.3](https://www.rfc-editor.org/rfc/rfc9110#section-5.2) and [§6.6.2](https://www.rfc-editor.org/rfc/rfc9110#section-6.6.2) |
| Two X-Zone occurrences | Names compare without regard to ASCII case. `west` precedes `east`. Moving X-Note before both preserves that relationship. | [RFC 9110 §§5.1 and 5.3](https://www.rfc-editor.org/rfc/rfc9110#section-5.3) |
| Our three writers | Announce each distinct name once, using its first spelling and first position. Emit every supplied occurrence in order, even across different names. | [Buffered library policy](RESPONSE-TRAILERS.md#two-limits-on-the-same-name) |

For these examples, X-Zone and X-Note are optional application fields defined as lists of labels. Repeated occurrences in one section can be combined in order. Neither field permits merging a trailer into the initial section. [Field definitions matter](https://www.rfc-editor.org/rfc/rfc9110#section-6.5.1). A sender must know that a field allows trailer use, and an announcement does not guarantee arrival.

## Where the earlier proof fell short

We proved that the list of selected names had no duplicates, that the line fit and that the next response began at the correct byte. Then we asked whether reading the serialized declaration actually recovered the selected names.

```mermaid
flowchart LR
    A["One candidate name<br/>X-A, X-B"] --> B{"Name validation"}
    C["Two names<br/>X-A and X-B"] --> B
    B -->|"Exclude only colon, CR and LF"| D["Both produce<br/>Trailer: X-A, X-B"]
    B -->|"Require RFC tokens"| E["One candidate rejected<br/>Two names accepted"]
    E --> F["Read two names<br/>X-A then X-B"]
```

[Lean's `ambiguous` theorem](../lean/TrailerNames.lean) supplies two different inputs that the old field type admits. Both produce the same declaration bytes. The field type was designed to establish where a line ends. It never promised that a name was safe inside a comma-separated list. The live writers already enforced the stronger rule. The gap was in the model.

[The token grammar](../lean/FieldWire.lean) excludes commas, spaces and tabs from names. Now the reader can split at commas and strip surrounding whitespace without changing a valid name. The same operation on every arbitrary field value would be wrong.

## How far the new proof reaches

The writer visits fields from left to right and remembers which names it has seen. The independent specification starts from the right. When it encounters an earlier spelling of a name, it removes any later entry for that name and prepends the earlier spelling.

| [Theorem](../lean/TrailerNames.lean) | What it establishes |
| --- | --- |
| `order` and `coverage` | The algorithms agree for arbitrary finite lists. Every supplied name occurs once in the declaration after case folding and keeps its earliest spelling. |
| `bytes` | Starting after the status line, read the serialized initial fields, find Trailer by name and recover the specified list. Every byte after the empty line survives. The reader receives no field count, offsets or expected names. |
| `splitLines` | Reading two Trailer values in sequence gives the same members as reading their comma concatenation. |
| `alphabet` | The [proof runner](../evidence/check-outbound.py) imports the live test's expected character set. Lean checks membership against the RFC token predicate on all 256 inputs. |

The byte theorem assumes at least one trailer, valid token names and no application-supplied Trailer header. Its reader extracts members from generated output. It does not specify how to recover from malformed peer lists. The [section and body theorem](../lean/TrailerEnvelope.lean) separately checks delivery across arbitrary partitions. These models do not establish that the compiled serialization loops implement every step.

## Change one byte

Replace the comma with a semicolon. `Trailer: X-A; X-B` has exactly the same length. A test with one name never executes the changed code. With two names the old Lean proofs still pass, including the complete body and suffix check. The independent `recover` proof fails.

[The executable control](../evidence/check-trailer-separator.py) makes the same edit in temporary C# and Blood builds. The handler tests first check a single name. They then check the chunk framing, both trailing fields, content and next response before comparing the declaration. Only the exact mismatch between the two separator bytes counts as the expected failure. In the [original native experiment](../tests/library#native-rattle-separator-control), Rattle still issued a verdict. We had specified when a response could send trailers. The caller chose the actual separator outside that contract.

## What changed in the writer?

The [new Rattle contract](../src/rattle/declaration/src/lib.rt) describes the entire buffer after one append. An empty buffer gets exactly the name. A nonempty buffer keeps every previous byte and gains exactly a comma, a space and the name. The same two calls now have a single allowed outcome.

```text
[]            + X-A   → X-A
X-A           + X-B   → X-A, X-B
X-A, X-B      + X-C   → X-A, X-B, X-C
```

| Change made in isolation | Evidence that catches it |
| --- | --- |
| Replace the comma in the [Lean serializer](../lean/TrailerEnvelope.lean) | The older length and suffix theorems still pass. `TrailerNames.recover` fails. |
| Write a semicolon inside the native helper, invert its empty check or omit the name | [Rattle rejects each implementation](../evidence/check-native-grant.py) before issuing a theorem. |
| Change the separator in the Rattle contract itself | [Lean](../lean/DeclarationAppend.lean) rejects agreement with the independent append rule. |
| Change the separator in the extracted C# or Blood helper | Lean rejects the corresponding agreement theorem. The live two-name test also detects this change in rebuilt applications. |

[The extractor](../verification/declaration.py) matches the complete helper instruction sequence in Release CIL and the complete helper body in Blood IR. It reads the literal bytes and checks that each writer contains a call to its helper. Lean models the recognized branches and successful byte appends on ASCII tokens. It proves that repeating this operation from an empty buffer, for any nonempty list of valid field names, lets the reader recover those names in order.

### What counts as empty in a shared response buffer?

The [C# writer](../src/csharp/Application.cs) already has bytes in its buffer when it writes the first name. It saves the offset immediately after `Trailer: `. If that offset is 180, a count of 180 means the name list is empty. After `X-A` the count is 183 and the next name needs a separator. Checking whether the entire buffer was empty would put a comma before the first name.

The [inspector](../verification/inspect/Program.cs) reads the actual UTF-8 literal embedded in the Release assembly. [`cilAtOffset`](../lean/DeclarationAppend.lean) proves that for any starting offset, comparing the count to that offset implements the same append rule, assuming the count is the offset plus the number of bytes already declared. We trust the caller to save the right offset, the bounded counts to fit in an integer and [`ResponseBuffer.Append` and `AsciiText`](../src/csharp/ResponseBuffer.cs) to add the requested bytes on success.

**One gap remains at the call site.** A caller could skip a name entirely. Each individual append would still satisfy its contract. The model assumes the writer calls the helper once per selected name in order. The live tests exercise selection, but we have no general proof connecting that loop to the model. The extraction code, runtimes, allocations and socket writes also remain trusted.

[Build the handler fixtures](../tests/library#handler-errors-and-configured-limits) and run from the repository root.

```sh
source env.sh
python evidence/check-outbound.py
python -m tests.library.response_trailers
python evidence/check-trailer-separator.py
```

The character tests pass numbers through a valid request. The handler constructs `X-A`, the selected character and `B`. Blood uses an octet. C# and Rattle construct the corresponding character, so values above 127 exercise the languages’ different string representations. All three writers accepted the same 77 choices with an offer, omitted those 77 without an offer and refused the other 179 in both modes. The [seven-server run](../comparison/boundary#reproduce-the-run) adds applications that choose different legal wire formats.
