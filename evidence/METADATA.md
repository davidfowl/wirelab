# How much framing did we consume?

[CVE-2024-22019](https://www.cve.org/CVERecord?id=CVE-2024-22019) motivates
a resource question independent of message validity. [RFC 9112 §7.1.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1.1)
requires ignoring unknown chunk extensions and recommends an aggregate
limit. The exact number and accounting method are local choices. The
exercise below tests our own resource policy and makes no claim about
reproducing or preventing the historical incident.

## Source observations

* [Go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/internal/chunked.go#L48-L84)
  accumulates excess bytes. Each chunk earns an allowance of 16 bytes
  plus twice its data size. The accumulated excess cannot go below zero
  and the reader reports an error above 16 KiB.
* [Apache](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/modules/http/http_filters.c#L99-L214)
  tracks size bits and whitespace separately. Those limits answer
  different questions from a whole-message overhead bound.
* [llhttp](https://github.com/nodejs/llhttp/blob/485eb19ecd469c37e40e3d5ae444415c7c4b2eae/src/llhttp/http.ts#L1043-L1083)
  has separate quoted-value and quoted-pair states. An escaped quote must
  not prematurely terminate an extension value.
* [Kestrel](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1ChunkedEncodingMessageBody.cs#L478-L505)
  distinguishes an immediate blank line from trailer fields.
  [nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_parse.c#L2359-L2404)
  also shows why passing trailers to another layer changes which code owns
  the final bytes. A zero-size observation by itself cannot discharge
  the complete-message obligation.

## Local contract

Charge the entire size line including extensions, excluding its terminator,
plus four bytes. For a nonempty chunk these bytes are the size CRLF and
data CRLF. For the last chunk they are the size CRLF and the terminating
blank line after the optional trailers. Budget trailer fields separately.
The trailer reader includes the final blank line in its own limit too.
The 1 MiB allowance is additional to the 16 MiB decoded-body allowance.
This fixed limit can reject a stream of many tiny legitimate chunks.
It simplifies capacity planning but requires workload-specific validation.

[Metadata.exact](../lean/Metadata.lean) proves successful accounting with
any given remainder is equivalent to a length equation over an independently
assembled byte list. The suffix and data lengths cancel. The model includes
arbitrary size lines and an empty trailer section. It does not validate
the size grammar or reason about time, allocation or trailer field content.
[The mutation](check-metadata.sh) charges only two delimiter bytes and
must fail that theorem. No corresponding native Rattle proof yet.

[The test](../tests/server/metadata_checks.py) keeps data at 128 bytes while varying
extension lengths. It checks one byte below, exactly at and one byte above
the cap. On success the following pipelined request must still work. On
failure the staged handler must return 400 and close. The live handler
after commitment can only abort. [Results](metadata.log) cover [C#](../src/csharp/Server.cs),
[Blood](../src/blood/server.blood) and [the dialect under rustc](../src/rattle/src/message.rs).

## Does a handler that drains still spend the same budget?

Yes, in the [public server checks](../tests/library/chunk_metadata.py) at [f158c4c](https://github.com/davidfowl/wirelab/commit/f158c4c). We checked the same 128 data bytes twice on C#, Blood and native Rattle. The first handler buffers them. The second reads one byte and then asks the server to drain the rest. The peer waits for that first read before it sends the rest. It includes one trailer and a queued GET.

| Framing bytes | Buffered | Read one byte and drain |
|---:|---|---|
| 1,048,575 | Exact echo, trailer observed, then GET | One trailer at completion, then GET |
| 1,048,576 | Same | Same |
| 1,048,577 | 400 and close, no successor | 400 and close, no completion or successor event |

The [new theorem](../lean/Metadata.lean) `Metadata.exactWithTrailers` allows any list of already classified trailer lines. The final blank line costs two bytes in each limit but occurs once on the wire. Each trailer field and its CRLF count only toward the trailer limit. Arbitrary successor bytes cancel from the length equation. The [controls](check-metadata.sh) separately drop one delimiter charge and omit the blank line from the trailer limit. Both must break verification.

The [C# cursor](../src/csharp/Server.cs) now parses the borrowed bytes before the next refill. The decoded body, line budget and extension table are unchanged. Hex conversion trusts .NET 11's `Utf8Parser`. The parser consumes individual octets, so quoted values can retain non-ASCII bytes. [Hosted checks](../tests/library/csharp/ChunkLineChecks.cs) exercise this on uploads and downloads. The proof assumes the reader found the right lines. It does not verify conversion, table dispatch, buffer lifetime or the compiled caller.

[Allocation and CPU comparison](../bench/csharp/chunk_lines) · [Go and Node case mappings](CVE-TESTS.md)

After building the public examples and the request-body adapters, run from the repository root.

```sh
source env.sh
bash evidence/check-metadata.sh
python -m tests.library.chunk_metadata
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll chunk-line
```
