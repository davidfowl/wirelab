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

## Can the C# reader skip the byte loop?

[The optimized reader](../src/csharp/Wire.cs) searches only the unread part of the current buffer. The first byte outside the content alphabet matters. Searching for the next CR alone could skip a disallowed control earlier in the line. The search set comes from the same generated table that the original loop uses.

```text
available                    action                     unread on success
X: a\r\nY: b\r\n             borrow X: a                 Y: b\r\n
X: a\r                       copy X: a, retain CR state  wait for the next byte
X: a\nb\r\n                  copy X: a, inspect LF       reject at LF
\r\n0\r\n  (cap zero)        return an empty line         0\r\n
```

The length guard applies even when the CR and LF are already present. A chunk data delimiter has a content limit of zero. The search returns the first stop even on a miss. A complete buffered line can return a borrowed view without entering the async reader. On a miss, copy only the checked content that fits the remaining allowance into the connection's rented scratch buffer. The same table handles each stop, the first excess byte and the byte immediately after CR. A refill cannot invalidate the saved prefix. A successful read consumes exactly through LF. Latin-1 preserves each accepted octet as a single character, including bytes above 127.

### What the new proof covers

The [inspector](../verification/inspect/BufferedLine.cs) reads the initialized search set and the classifier from the Release library and the direct fixture independently. The [translator](../verification/buffered_line.py) recognizes the search helper's instruction sequence, checks the call targets and branch destinations, requires the search result to be stored before any branch and exports the signed comparison used for the limit. [Lean](../lean/BufferedLine.lean) checks the following obligations.

| Theorem | Obligation |
| --- | --- |
| `observed` | All 256 entries of the live search set agree with the complement of the content alphabet. |
| `hit` | The modeled probe succeeds exactly when the current buffer contains a valid complete line within the limit. It returns the line and the precise suffix. |
| `bulk` and `resumeSame` | Copying an allowed run within the remaining budget has the same effect as advancing the table once per byte. Resuming at the first stop or first excess byte works for every in-budget prefix. |
| `same` and `exact` | For every buffer and every possible continuation, the combined reader reaches the same state as the scalar model. Completion is equivalent to the independent grammar, including at cap zero. |

The translator rejects replacing the exported search index with the cap even when the return value stays correct. Another control removes LF from the observed stop set. Lean rejects `observed`. A third changes the extracted limit branch from `>` to `>=`. Lean rejects `hit` because the fast path now misses valid lines exactly at the limit. **That last change can leave the wire behavior correct.** The split reader can still accept those lines. The stronger obligation specifies which complete lines the fast path must handle.

The proof assumes the extractor, .NET search and decoding operations, valid span offsets and the caller's cursor updates. It models the unread suffix as a list. It does not verify the JIT or the asynchronous socket loop. The executable checks cover 12,300 probe comparisons and 2,096 reads per assembly. They include all byte values, controlled refill positions, empty delimiters, maximum-length lines and a second line whose bytes must survive.

```sh
source env.sh
python evidence/check-buffered-line.py
```

See the [original allocation and socket experiments](../bench/csharp) and [segmented reader study](../bench/representations/segments/) for the cost of the two paths.
