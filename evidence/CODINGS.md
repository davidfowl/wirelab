# When is a transfer coding final?

[Kestrel's final-coding test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/MessageBodyTests.cs#L664-L676)
requires 400 when another coding follows chunked in a request. What if
the field is repeated, the last coding is unknown, or an earlier parameter
contains a comma? These questions motivate separate contracts.

## Contract and policy

* [RFC 9110 §5.3](https://www.rfc-editor.org/rfc/rfc9110#section-5.3) requires
  preserving the order of repeated values. [§10.1.4](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.4)
  allows quoted transfer parameters. Splitting on every comma loses information.
* [RFC 9112 §6.1](https://www.rfc-editor.org/rfc/rfc9112#section-6.1)
  prohibits senders from applying chunked twice. We reject repeated chunked
  on receipt. We also reject parameters on chunked, empty-only fields, and
  more than 16 empty list members in the C# and dialect scanners.
  The last bound is local policy.
* [§6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) assigns the
  message boundary. For an ordinary request with a transfer coding and
  no length field, a non-chunked final coding requires 400 and closure.
  For an ordinary response it implies close delimitation. HEAD, no-body
  status codes, handoff and conflicting length fields have separate rules.
* A valid boundary does not imply a decoder exists. The dialect server and
  Kestrel middleware return 501 and close for recognized chains with
  unsupported codings before application dispatch. The dialect client
  refuses unsupported bodies. No transfer decompression is claimed.

## From the spec to a compiled method

[Codings.lean](../lean/Codings.lean) compares a five-state scan to a
specification that counts chunked occurrences and inspects the final token.
The input consists of tokenized field lines in encounter order. An empty
token stream has the initial state. The adapters separately reject a
present field with no tokens. Theorems cover arbitrary token lengths and
grouping into complete field lines. Byte fragmentation inside a token and
the validity of quoted strings are outside those theorems.

[tools/generate.py](../tools/generate.py) emits the ten transitions into three languages.
[CodingIL.uniqueFinal](../lean/CodingIL.lean) checks the release C# lookup
method under the restricted CIL model and proves the result for arbitrary
repetition of that lookup. This assumes the correct initial state, token
classification, call order and final state interpretation. Reflection,
the table snapshot and runtime remain trusted. The [C# adapter](../comparison/kestrel/Codings.cs)
receives Kestrel's already parsed headers. The [dialect adapter](../src/rattle/src/codings.rs)
consumes bounded field lines. [Blood](../comparison/blood-http/main.blood) checks the
singleton accepted by the [locked package](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/pkg/http/http.blood#L1045-L1066).
Its earlier rejection paths do not pass through our table.

[AnTT](../antt/src/Lib.antt) proves that splitting the token list preserves
the result and that a second chunked is terminal across arbitrary intervening
and later tokens. Its [negative control](coding-antt.log) breaks secondChunk.
The CIL control changes a captured cell and requires transition to fail.
Both are model-level mutations. See [the native checks](NATIVE.md) for the later component proofs.

## Local regression evidence

The [eight wire cases](../tests/framing/coding_checks.py) distinguish an
unsupported coding (RFC 9112 §6.1) from a local restriction on field lines.
All three fixtures should accept mixed case and reject duplicate chunked.
Each error must signal closure and reach EOF without a client close request.

| Transfer-Encoding input | Kestrel middleware | Blood comparison | Rattle wire |
| --- | ---: | ---: | ---: |
| One field containing `gzip, chunked` | 501 | 501 | 501 |
| Two fields, `gzip` then `chunked` | 501 | 400 | 400 |
| One field containing `ext;x="a,b", chunked` | 501 | 400 | 501 |

The [Rattle request reader](../src/rattle/src/message.rs) refuses a second
field before calling `coding.push` again (#88). The Lean grouping theorem
assumes those tokens reached the scanner. It cannot establish which field
lines the reader accepts. The comparison fixtures do not exercise the public
C# or Blood listeners.

At [577bcd8](https://github.com/davidfowl/wirelab/commit/577bcd8),
reviewer `root` on `wirelab-callback-outcomes` reproduced the old
split-field mismatch and [reported full interop passing](https://github.com/davidfowl/wirelab/issues/139)
with the changed expectation. The reviewer rebuilt Kestrel and Blood
and checked 60 source hashes and the verdict bytes for a cached native
Rattle executable. No production parser changed.

Flipping one expected 400 or 501 at a time in synthetic replies failed
all nine cells above. A peer waiting for the final chunk and sending a
nonempty error body still passed. This test sends the entire request up
front. The separate [transfer checks](../tests/framing/transfer_checks.py)
withhold the body on direct servers.

After building, run `RATTLE_EXE=src/rattle/bazel-bin/wire python -m tests.framing.coding_checks`
for native Rattle. The [older compatibility run](coding-close.log) predates
the single-field policy. [Dialect tests](../src/rattle/compat_tests.rs) exercise response
classification over multiple buffer capacities. [Blood tests](../comparison/blood-http/coding_tests.blood)
exercise all ten transitions independently of the package parser.

These obligations address aspects of CVE-2022-32213, CVE-2022-32215
and CVE-2024-1135. The [ledger](CASES.md) records the remaining gaps.

## Direct implementation and verification

The [C# scanner](../src/csharp/TransferChain.cs), [Blood scanner](../src/blood/codings.blood)
and [Rattle source](../src/rattle/src/codings.rs) now keep ordered state across
all occurrences. They allow at most 16 empty members across the head and
reject a present field sequence containing no coding. They check quoted
values before treating commas as list separators. The supported transfer
decoder is chunked. The servers check support before issuing 100 Continue.

| Request with Transfer-Encoding | First decision when the rest of the head is valid |
| --- | --- |
| Malformed list, repeated chunked, nonfinal chunked, missing final chunked, or conflicting Content-Length | 400 and close |
| One final chunked preceded by an unsupported coding | 501 and close |
| Only chunked | Read chunks, sending 100 first if requested |

The 400 choice for ambiguous framing is distinct from the 501 recommendation
for unimplemented coding. See [RFC 9112 §6.1](https://www.rfc-editor.org/rfc/rfc9112#section-6.1)
and [§6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3). Clients
can accept valid coding metadata on HEAD and 304 without invoking a decoder.
They fail closed on a body that requires a missing decoder.

### What changed after reading the implementations

* [Go transfer.go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer.go#L634-L645) explicitly checks one field and a single supported value.
* [nginx ngx_http_request.c](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L2048-L2079) compares seven bytes and rejects a simultaneous length. Its unknown-value branch uses 501. We check whether framing requires 400 first.
* [Apache http_filters.c](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/modules/http/http_filters.c#L470-L499) distinguishes proxy responses read until close from requests. This motivated separate client metadata and body tests. These are observations of particular branches, independent of earlier validation.

### Proof and negative controls

Run `bash verification/prove.sh` for the proofs and the loopback controls.
[Admission](../lean/Admission.lean) assumes tokenized field occurrences,
a classified length and a present Transfer-Encoding field. [CapabilityIL](../lean/CapabilityIL.lean)
composes three observed C# instruction sequences under the restricted
interpreter. For every grouping and length of the token sequence,
a zero result occurs exactly for a single chunked token with absent
Content-Length. A 501 requires an otherwise usable boundary and at
least one other token. A 400 means no usable boundary under our policy.
The [proof run](cap-cil.log) rejects mutations to the transition and to
the decoder capability lookup. The [AnTT control](chain-antt.log)
rejects treating an arbitrary positive number of other codings followed
by chunked as decodable. The native [coding and framing decisions](NATIVE.md) have separate proofs.

The [caller experiment](CALLER.md) removes the check, jumps around it,
or reverses the support flag in separate C# builds. The three lookup
snapshots stay identical. Each changed caller sends 100 in place of 501.
Lean now rejects each mutation by checking the compiled caller as well.
Raw field scanning, classifier outputs, request identity, actual dispatch
and shutdown remain trusted.

Run `python -m tests.framing.transfer_checks` with listeners stopped. [Results](cap-live.log)
cover 682 ordered lists and field partitions over two representative
tokens of lengths one through five, plus 15 syntax, limit and conflict
cases per direct server. All request tests withhold the body until the
first response. Successful cases pipeline a second request. Refusals
require EOF. Each client also checks two metadata boundaries and five
failed replies. The Rattle result uses the compatibility build.
