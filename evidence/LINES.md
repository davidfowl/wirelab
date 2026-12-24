# Which CRLF belongs to the message?

A three-byte chunk can contain the bytes `a CR LF`. Those three octets
belong to the application. An additional CRLF must follow them. The next
chunk size begins after that second LF. Treating the bytes inside the
payload as the delimiter loses data. Searching for a later line ending
after the declared payload can consume part of the next message.

## What the sources establish

[Kestrel's parser tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/HttpParserTests.cs#L102-L175)
exercise two handling modes for bare LF and distinguish the resulting
diagnostics. [RFC 9112 §2.2](https://www.rfc-editor.org/rfc/rfc9112#section-2.2)
permits a recipient to recognize a single LF when parsing the start line
and fields. This project always requires CRLF in those positions.

[Go's tests](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/internal/chunked_test.go#L282-L310)
separate size, extension and data endings. [Its chunk line reader](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/internal/chunked.go#L155-L185)
checks for earlier CR bytes too. [RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1)
requires CRLF after the size with its optional extensions and again after
each nonempty chunk's data. The start-line exception does not apply.

| Historical lead | Obligation examined here | Remaining evidence |
|---|---|---|
| [Node CVE-2022-35256](https://www.cve.org/CVERecord?id=CVE-2022-35256) | Require the same line grammar before interpreting each field | Strictness is local policy. Other recipients can normalize first. Historical integration and peer agreement remain open. |
| [Go CVE-2025-22871](https://www.cve.org/CVERecord?id=CVE-2025-22871) | Locate the exact end of a chunk size line, including any extensions | The line theorem precedes hex and parameter parsing. It does not prove their interpretation or the original fix. |
| [h11 CVE-2025-43859](https://github.com/python-hyper/h11/security/advisories/GHSA-vqfr-h8mv-ghfj) | Require exactly CRLF immediately after the counted data | Prove that every live caller starts the check at precisely the declared offset. |

[Record digests](record-sources.json) and [version metadata](record-versions.json)
pin the source for these examples. None is a claim to have prevented
an incident in another implementation.

## An executable grammar

[StrictLine](../lean/StrictLine.lean) allows HTAB, space, visible ASCII and
obs-text as content at this layer. A narrower production may further
restrict these bytes. Its grammar expresses equality of the original
input with content, CRLF and an arbitrary suffix, together with a length
bound. The stepper stores whether CR has arrived, rejects other controls,
and publishes only after LF. The exact theorem proves both directions
for arbitrary byte strings and length limits. Rejecting every input fails
the reverse direction. The split theorem permits cuts between any bytes,
including the two delimiter bytes.

* For ordinary lines the content limit is 8,192 octets. For a chunk
  data delimiter the content limit is zero. Reject an impossible prefix
  immediately. The former C# and Blood paths read an entire line before
  checking whether it was empty.
* [The generator](../tools/generate_line.py) emits 512 decisions for two
  states and all 256 octets. [C#](../src/csharp/Wire.cs),
  and the Rust compatibility code use the cells for requests and
  responses. [Blood](../src/blood/line_table.blood) now uses comparisons
  checked against the same table by the generator and against the
  classifier through [extracted LLVM IR](BLOOD-IR.md). A caller stops after the LF and keeps the unread bytes.
* [StrictLineIL](../lean/StrictLineIL.lean) compares the observed .NET
  Release table to the generated specification. The restricted CIL
  interpreter checks the method's field token, indexing, array load and
  return. [The resulting theorem](line-il.log) lifts this operation into
  the modeled scan. It assumes correct iteration, offsets and arguments,
  an unchanged private array, and correct runtime semantics. It does not
  prove any whole socket reader. [AnTT](../antt/src/Lib.antt) checks
  lineSuffix, noBareLF and oweLF on classified bytes. The [native Rattle decision](../src/rattle/lines/src/lib.rt) is proved separately.
  [LineBridge](../lean/LineBridge.lean) proves its translated clauses determine
  the C# action and lifts them to the modeled reader. The socket loop remains open.

## Controls and reproduction

One changed table cell permits LF while still scanning. [Lean rejects the
recompiled method](line-negative.log). The failed proof log intentionally
shows Lean's placeholder for the failed theorem. [Two isolated builds](line-control.log)
accept the valid delimiter. Only the changed listener accepts LF alone.
[The live tests](line-live.log) check 255 wrong first bytes and 255 wrong
second bytes after a CR, without sending any more bytes or EOF. Ten cuts
after CR cover request lines, the body and trailers. The positive case
requires exact recovery of the next request. The response tests include
a subsequent 204. TCP may coalesce writes. The Rattle execution used rustc.

With the direct targets built, run these commands from the project root
in order, with listeners stopped.

```sh
source env.sh
python tools/generate_line.py
bash verification/prove.sh
bash evidence/check-antt.sh
python evidence/check-line-control.py
python -m tests.framing.line_checks
```
