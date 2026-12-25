[Specification guide](README.md) / [Response writer](OUTBOUND.md) / **Field bytes and order**

# What can change without changing the length?

Suppose a handler returns two links. The first title contains a comma. The second contains a colon.

```http
Link: </a>; rel=first; title="a,b"
Link: </b>; rel=last; title="c:d"
```

Swap those lines. The field count, total bytes, length of the body and start of the next response all stay the same. A reader still sees **a different ordered list**. Our [first budget proof](SECTIONS.md#how-many-fields-can-a-handler-return) deliberately allowed every permutation. We needed a separate claim about what the reader recovers.

## Which differences matter?

[Link is list-valued](https://www.rfc-editor.org/rfc/rfc8288#section-3). [RFC 9110 §§5.2–5.3](https://www.rfc-editor.org/rfc/rfc9110#section-5.2) permits combining these two lines in order. A proxy forwarding the message must preserve the order of values for the same name. Splitting on every comma would invent a third item. The rule for Link does not give a writer permission to combine arbitrary fields.

We gave seven servers those links and an `X-Label` with two spaces on either side of `red:blue`. Each `·` below is one space. The first colon separates name and value.

```text
Go                         X-Label:·red:blue
Kestrel, Node, nginx       X-Label:···red:blue··
C#, Blood, native Rattle   X-Label:···red:blue··
```

All seven sent two Link lines in order. Go emitted **four fewer bytes** for the label. [RFC 9112 §5](https://www.rfc-editor.org/rfc/rfc9112#section-5) permits optional whitespace around the value. A recipient excludes that whitespace when extracting the [field value](https://www.rfc-editor.org/rfc/rfc9110#section-5.5). All seven therefore delivered `red:blue`. [See the production sources, versions and replay conditions](../comparison/boundary#what-happens-to-spaces-and-repeated-fields).

Our buffered writers promise to copy the supplied bytes and insert one space after the colon. That **local choice** gives us two different checks.

```mermaid
flowchart TD
    A["Handler · two Link entries and a padded label"] --> B["Write each name, colon, SP, value and CRLF"]
    B --> C["Read raw lines in order"]
    C --> D["Keep bytes after first colon"]
    D --> E["Check exact size, spaces and original order"]
    C --> F["Exclude surrounding optional whitespace"]
    F --> G["Compare label value and ordered links across servers"]
```

## What did the clients publish?

The initial comparison could catch a missing field on the wire. The client fixtures exposed only status and content, so they could discard **both** links and still pass. We added [an opt-in field result](../tests/client) and replayed the [two captured pipelines from every server](../comparison/boundary#did-the-clients-get-the-same-fields). All 21 server–client pairs passed both orders.

Here is a separate control with three possible sources of fields on one request.

```mermaid
sequenceDiagram
    participant S as Origin
    participant C as Buffered client
    participant A as Consumer
    S->>C: 103 with a Link
    S->>C: 200 with two Link entries and a label
    S->>C: One content byte, zero chunk, X-Tail
    alt Final blank line complete
        S->>C: CR LF
        C->>A: Final headers in order, status 200 and one byte
    else EOF after CR
        C->>A: Failure with no published fields or body
    end
```

The first Link belongs to the informational response. The trailer belongs to its own section. Neither appears in the initial fields of the final response. The [socket test](../tests/client/client_pipeline.py) also checks that a following 204 inherits nothing. Withholding all output until completion is the buffered fixture’s policy. A streaming interface needs a separate way to signal late failure.

## How many bytes fit?

Our line limit is 8,192 bytes **before** CRLF. [RFC 9110 §5.4](https://www.rfc-editor.org/rfc/rfc9110#section-5.4) leaves limits to implementations. Even an empty value costs the separator. The complete head also pays for each line ending, the status line and the final blank line.

| Name bytes | Value bytes | Bytes before CRLF | Buffered API result |
| ---: | ---: | ---: | --- |
| 0 | 8,190 | 8,192 | Reject the empty name |
| 1 | 8,189 | 8,192 | Fits exactly |
| 8,190 | 0 | 8,192 | Fits exactly, including the space |
| 8,190 | 1 | 8,193 | Reject before writing |

The fixtures use `N` for each name byte and `v` for each value byte. The implementation first requires a name length in 1…8,190. Only then can it safely subtract the name length from 8,190 and compare the remaining room with the value length. This avoids adding two untrusted lengths in a machine integer. The independent specification uses addition over natural numbers.

**A separate API decision surfaced here.** Blood already rejected `Host` and `Expect` through a shared name filter. C# and the Rattle library allowed them. We made the buffered APIs reserve both request fields, in addition to the [other reserved names](../examples). This is a project restriction. A length proof cannot choose that policy. The socket tests try three case variants of each reserved name and permit the corresponding `X-` prefixed names.

## What the proofs say

| Question | Evidence | Boundary of the claim |
| --- | --- | --- |
| Can a writer grant one extra byte or lose the last byte? | [Native Rattle](../src/rattle/outbound/src/lib.rt) verifies four clauses for `field_fits`. [Lean](../lean/ResponseField.lean) proves those clauses determine a unique result, then derives the width from the rendered field. | Rattle verifies the decision over lengths. The caller still supplies them. |
| Do the other compiled decisions agree? | Lean recognizes the complete 28-byte .NET 11 Release CIL helper. The [extractor](../verification/outbound.py) matches the [Blood LLVM helper](../verification/ir/response_field_fits.template) and checks its use in the encoder. Lean checks both arithmetic models, including defined unsigned subtraction. | C# lengths must come from nonnegative string lengths and accepted text must be ASCII. The extractor and instruction interpretations are trusted. Neither the JIT nor optimized machine code is verified. |
| Will the head fit? | [`ResponseHead.fitsHead`](../lean/ResponseHead.lean) derives all widths from bytes. It proves equivalence with the receiver budget for 100 fields, 8,192 bytes per field and 65,536 bytes in the head. | Date has 29 bytes without CR or LF. C# and Blood put Connection before handler fields, Rattle after. The theorem covers both placements and the optional final length. |
| What does the reader get back? | `ordered` recovers every raw pair, including the inserted space. `segmented` gives the same pairs and untouched remainder for every partition of the field section and remainder, even between CR and LF. | Names are nonempty and exclude colon, CR and LF. Values exclude CR and LF. This models structural separation. Token validity, name reservations, whitespace normalization and Link grammar are separate. |
| What is the application value? | `normalized` proves ordered pairs for every partition after name conversion and trimming. [`FieldValue.padding`](../lean/FieldValue.lean) proves that adding any number of outer spaces and tabs leaves the value unchanged, even if the original value is empty. `interior` checks a tab between two non-whitespace bytes. | The [Blood check](../evidence/check-trailer-observation.py) verifies the compiled name conversion for all 256 byte inputs and checks for its call in the response parser. The complete loops and the time of publication still rely on tests. |
| Where does the next response start? | `boundary` scans the modeled fields after the status line, finds the generated length if present, applies the accepted body plan and returns the exact original suffix. | The method and status are known. The writer uses canonical Content-Length spelling, the application supplies no competing length, the body is at most 16 MiB and the head fits. This reader is specific to the writer. |

These results connect selected compiled decisions to a Lean serializer and reader. The [C#](../src/csharp/Application.cs), [Blood](../src/blood/application.blood) and [Rattle](../src/rattle/src/lib.rs) loops that validate, assemble and send a response still have to implement that model. Socket checks exercise that connection. A proof that no partial head reaches the transport on every error path remains open.

## Try to break the claim

1. Charge only the colon, or reject an exactly full line. The [native mutation checks](../evidence/check-native-grant.py) require Rattle to reject both changes. Lean also rejects an extra byte in CIL and a one-byte separator in Blood IR.
2. Reverse the modeled fields. The theorem `reversed` shows that for any two same-name fields with different values, the lengths still agree and the decoded pairs differ. The [proof runner](../evidence/check-outbound.py) requires the changed encoder to fail `ordered`. Returning raw pairs unchanged must also break `normalized`.
3. Run the [handler checks](../tests/library#response-field-limits). At the exact limit they exercise all 8,191 allocations between name and value. Including nearby sizes and name tests, each writer passed **8,235 responses with a successor and 50 refusals**. A refusal must be a single empty 500 followed by EOF.

From the repository root, [build the native handler fixtures](../tests/library#handler-errors-and-configured-limits) and use the [native verification setup](../evidence/NATIVE.md).

```sh
python evidence/check-native-grant.py --outbound
python evidence/check-outbound.py
python evidence/check-trailer-observation.py
python -m tests.library.response_fields --all-splits
```

The [seven-server comparison](../comparison/boundary#reproduce-the-run) checks the links and label separately. It does not impose the project's line limit on production servers.

## Can a handler split a response?

Node.js once wrote whatever a handler put in a field value, so a value holding CR LF became a second field or a second response (CVE-2016-2216, CVE-2016-5325). Apache httpd had the same class of bug twice (CVE-2023-38709, CVE-2024-42516).

In all three libraries a handler's field name must be a token, and a value may hold a tab and visible ASCII only. Anything else refuses the whole response. The client gets one 500 with `Connection: close` and no body, the handler's field never reaches the wire, and a request already waiting on the connection is not served. The handler API has no reason phrase to fill in, so that path does not exist.

The [test](../tests/library/response_injection.py) asks a handler in each library for a field name holding each of the 179 bytes that are not token characters, and a field value holding each of the 32 control bytes other than tab. It first checks that an allowed byte comes back and that the next request is then served. `python evidence/check-response-injection.py` removes the check from each library in turn. Each altered build then sends two responses for a NUL in the field, and the test fails. Rattle's altered builds use rustc.

We refuse more than the RFC requires for a value. [RFC 9110 §5.5](https://www.rfc-editor.org/rfc/rfc9110#section-5.5) forbids CR, LF and NUL. We also refuse the other control bytes, DEL and bytes above 126.
