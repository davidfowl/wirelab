# When can an origin send 304?

A client holding the current representation can avoid a transfer. It must first ask a conditional question. An unconditional GET to /status/304 previously returned 304 on the direct servers. That made a useful body-boundary test possible while violating the origin semantics in [RFC 9110 §15.4.5](https://www.rfc-editor.org/rfc/rfc9110#section-15.4.5). The path now selects the same three octets as /health. The test supplies a validator explicitly. The separate comparison fixtures still manufacture a status for framing tests.

## One decision that changed our proof

The selected representation has the strong entity tag `"ok,v1"`. The comma is data inside the quotes. Consider this request with CRLF line endings.

```http
GET /health HTTP/1.1
Host: local.test
If-Match: W/"ok,v1"
If-None-Match: "ok,v1"

```

The client supplied weak evidence that it holds the same content. If-Match requires a strong comparison. It fails, so the response is 412. If we accidentally use weak comparison for both fields, the first check succeeds and the second leads to 304. Both responses have an empty body here. A test that only verifies the next message offset misses the error.

| Field values on GET or HEAD | Expected result |
|---|---|
| Neither condition | 200 with Date, ETag and Last-Modified |
| If-Match with the weak tag only | 412 |
| If-None-Match with the weak tag only | 304 with Date and ETag |
| Both fields as above, in either order | 412 |
| Both fields with the strong tag | 304 |
| If-None-Match with a different case inside the quotes | 200 |

The [experiment](../evidence/check-conditions.py) changes the boolean argument at one C# call site in a temporary build. The two extracted table methods, metadata tokens and cells agree exactly. The socket test observes 412 on the original and 304 on the altered build, then checks the following response on the same connection. We added a separate check of how the caller supplies the argument.

## Contract and evidence

* [RFC 9110 §8.8.3](https://www.rfc-editor.org/rfc/rfc9110#section-8.8.3) gives the case-sensitive weak prefix and opaque tag alphabet. Bytes 33, 35 through 126 and 128 through 255 are data. A quote closes the tag, including after a backslash. [TagSyntax](../lean/TagSyntax.lean) proves a two-way characterization of one tag for a supplied strength and arbitrary suffix. [TagSyntaxIL](../lean/TagSyntaxIL.lean) substitutes the extracted C# octet classifier into this Lean reader. The negative build admits a space.
* [§13.1](https://www.rfc-editor.org/rfc/rfc9110#section-13.1.1) distinguishes a wildcard testing existence from a list testing a selected tag. [Conditions](../lean/Conditions.lean) relates a list scan to an independent existential witness, proves that splitting a list preserves the result and covers missing, untagged and tagged selections. The AnTT [model](../antt/src/Lib.antt) treats the relation between each candidate and the current tag as input. It checks split lists, sticky matches, comparison strength and precedence.
* [§13.2](https://www.rfc-editor.org/rfc/rfc9110#section-13.2) puts normal checks first. The direct listeners ignore these conditions for routing failures, OPTIONS, CONNECT and the protocol switch. If-Match precedes If-None-Match. For the latter, a match means 304 for GET or HEAD and 412 for other applicable methods. [ConditionsIL](../lean/ConditionsIL.lean) checks that the actual compiled decision implements the contract on classified inputs. Swapping the outcome when both checks fail must break the proof.
* [The caller extractor](../verification/tag_caller.py) follows the normalized name and value from the tuple locals in `Session.MoveNext` to the observer call. It checks the two name comparisons and field destinations in [the fixture override](../src/csharp/FixtureApplication.cs). The public application receives these fields without automatic handling of the fixture’s validators. It rejects alternate normal entries into the argument sequences. [TagCaller](../lean/TagCaller.lean) checks the extracted loads and literal at both calls under restricted CIL semantics and connects the comparison flag to the witness predicate. This trusts the disassembler, metadata and extractor. It assumes the correct virtual dispatch to this fixture, name dispatch, value local contents and the behavior of Push. Full byte-to-list refinement and a proof of the network effects remain open.

## Service policy

The static bytes `ok\n` own the validator on /health and /status/304. A representation change requires a new strong tag. The authority view has a current representation without a tag. It can match a wildcard. The 204 fixture and the stateless POST operations have no stored representation. The write branch for a matching existing representation is modeled but has no persistent application resource here.

Repeated tag-list fields accumulate matches. The reader consumes the whole list even after a hit. We reject mixed or repeated wildcards, malformed syntax on applicable routes, more than 16 empty elements per field name, and conditional fields in trailers. These are explicit local rejection policies. A completed request with unused content must still reach its boundary before reuse. With an expected upload and a known 304 or 412 the server sends the final response and closes without inviting the body. [Date validators](VALIDATORS.md) add two time comparisons to the ordering. [Ranges](RANGES.md) follow successful preconditions. Mutable resources, cache storage and general client revalidation remain open.

## Source comparisons and reproduction

[Go tests](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/fs_test.go#L1011-L1043) distinguish weak matches, case and empty elements. [Go’s control flow](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/fs.go#L646-L679) and [Apache httpd](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/modules/http/http_protocol.c#L602-L667) expose the order of checks. [nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_not_modified_filter_module.c#L71-L90) passes different flags at two calls. [Node](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/internal/http/incoming.js#L385-L391) treats repeated If-None-Match as comma-joinable. These observations informed the local tests. They do not measure defects or security impact in those servers.

Run after building the direct binaries.

```sh
source env.sh
bash verification/prove.sh
python -m tests.server.condition_checks
python evidence/check-conditions.py
bash evidence/check-antt.sh
```

[Recorded results](../evidence/conditions.log) cover every octet inside a tag, 200 ordered GET and HEAD cases per listener and every two-write split of a chunked conditional request plus a pipelined successor. TCP can coalesce writes. The schedule tests complement the Lean list theorem. Rattle wire checks use the Rust compatibility build.
