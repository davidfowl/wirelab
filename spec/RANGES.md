# Byte range obligations

The three direct origins serve byte ranges for GET on /health and /status/304.
Their clients request one closed interval and validate single-part responses.
The immutable fixture contains three octets, `ok\n`. [Page 27](../walkthrough.html)
shows how clipping a number too soon changes which bytes the client receives.

## From source to contract

[Go tests](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/fs_test.go#L44-L70)
express expected intervals with an exclusive upper bound. The wire includes
the last position. [nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_range_filter_module.c#L360-L408)
clips the end, computes lengths and guards cumulative size.
[Apache](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/modules/http/byterange_filter.c#L460-L486)
separates overlap, reversal and count limits from the unsatisfiable response.
The [Go If-Range tests](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/fs_test.go#L1050-L1131)
also suggest testing strong equality and a date one second too new.

The pinned [ASP.NET Core static-file tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Middleware/StaticFiles/test/UnitTests/RangeHelperTests.cs#L75-L90)
use comma-separated inputs without a byte unit. Reading the [shared helper](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Shared/RangeHelper/RangeHelper.cs#L40-L63)
reveals a broader application policy. It ignores any comma or repeated field
before parsing the unit. This decision belongs to the helper above Kestrel.
Our tests distinguish a missing unit from a valid list and from an empty list
element, so a missing unit alone cannot explain a passing multiple-range test.
The two files can be read in the sparse comparison repository using
`git show HEAD:src/Shared/RangeHelper/RangeHelper.cs` and
`git show HEAD:src/Middleware/StaticFiles/test/UnitTests/RangeHelperTests.cs`.


[§14.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-14.1.1)
makes a reversed interval invalid. Clipping the numbers before comparing them
can lose this distinction. For a three-byte representation, 99-98 is invalid
while 98-99 is valid and unsatisfiable. Both pairs clip to (3,3). A reader
can strip leading zeros and compare significant lengths and digits first.

[§14.1.2](https://www.rfc-editor.org/rfc/rfc9110#section-14.1.2)
defines satisfiability separately from the set of octets selected.

| Member | Valid | Satisfiable for length n | Requested octet i, where i < n |
|---|---|---|---|
| a-b | a ≤ b | a < n | a ≤ i ≤ b |
| a- | yes | a < n | a ≤ i |
| -k | yes | k > 0 | n ≤ i + k |

For n = 0, -1 is satisfiable and selects no octets.
[§14.2](https://www.rfc-editor.org/rfc/rfc9110#section-14.2)
permits ignoring Range on an empty representation. The readers can take this path without manufacturing an inclusive last position of −1.

## Origin decisions

[§14.2](https://www.rfc-editor.org/rfc/rfc9110#section-14.2) limits range
processing to eligible GETs whose ordinary result would be 200. All earlier
preconditions run first. HEAD ignores Range and returns full metadata.
Our origins advertise Accept-Ranges on 200 and 206 for the immutable fixture.

| Request after ordinary checks | Local action |
|---|---|
| Range missing, repeated, malformed or unknown unit | Ignore the whole field, return 200 |
| [If-Range](https://www.rfc-editor.org/rfc/rfc9110#section-13.1.5) present | Require a single exact strong tag or the exact strong Last-Modified instant. Otherwise return 200, even for an unsatisfiable range. |
| Valid byte set with no satisfiable member | [416](https://www.rfc-editor.org/rfc/rfc9110#section-15.5.17) with Content-Range bytes */3 and zero content |
| Satisfiable set | [206](https://www.rfc-editor.org/rfc/rfc9110#section-15.3.7) with one inclusive Content-Range, length of the slice, ETag and body. Omit Last-Modified when If-Range was sent. |

The timestamp is strong because the origin knows the fixture has never
changed twice during its timestamp second. This premise requires fresh
justification for any mutable store. A 416 before an expected body closes
without 100. Otherwise we consume the complete request before reuse.
Range and If-Range in trailers are rejected by local policy.

A reversed member invalidates the entire set. We ignore sets exceeding 16
members or 16 empty elements. A valid out-of-bounds member contributes no
bytes. We merge overlaps and gaps up to 63 octets, below the overhead of
another MIME part. If a gap exceeds this bound during the scan, the server
ignores the field. All intervals on this fixture can coalesce. The between-part
gap rule is a local choice permitted by [§15.3.7.2](https://www.rfc-editor.org/rfc/rfc9110#section-15.3.7.2).
There is no multipart encoder or decoder yet.

## A negative control with an unchanged lookup

For `Range: bytes=1-1,99-98`, the normative defect is the reversed second
member. Returning 200 for an invalid set is our policy. A [rebuilt C# server](../evidence/check-range-order.py)
compares the bounded offsets instead. It sees 3 and 3, discards that member
and sends byte 1 alone. Both builds have identical status lookup bytes and
table cells. With the reversed member alone the changed server returns 416.
The controls also use leading zeros and numerals of up to 4,000 digits.

## Recipient contract

The range client takes two unsigned closed offsets bounded by 16,777,216.
It stages the transfer-decoded body under the existing 16 MiB cap. A 206
requires one [Content-Range](https://www.rfc-editor.org/rfc/rfc9110#section-14.4)
in bytes, a nonempty interval within the request, exact decoded size and,
when known, a total greater than the last position. It rejects multipart
responses to its single-member request. A 200 is a complete replacement.
A 416 can omit Content-Range or carry an unsatisfied byte range with a
decimal total. Its content is reported as an error response.
The output line gives status and size, plus actual inclusive endpoints
for a 206, followed by the body. For instance `206 1 1-1` precedes byte `k`.
The [publication check](DELIVERY.md) verifies the compiled C# guard and its arguments to the writer. The client does not combine cached ranges. Requests target /health on
the loopback test ports. It does not yet generate If-Range.

## What is proved

* [ByteRanges](../lean/ByteRanges.lean) proves clipping equivalence for
  decimal folds, exact membership, slice length, byte identity, single
  member status and containment with a bounded gap in one merge.
* [DecimalOrder](../lean/DecimalOrder.lean) proves that comparing significant
  lengths and then digits preserves unbounded numeric order. The proof
  covers arbitrary leading zeros. [ReturnedRange](../lean/ReturnedRange.lean)
  proves the normalized client checks equivalent to a contract over every
  delivered index and proves the single closed interval round trip.
* [RangeGateIL](../lean/RangeGateIL.lean) executes the compiled C# lookup
  under restricted CIL semantics given the plan and validator result.
  [AnTT](../antt/src/Lib.antt) checks earlier failures, cached responses
  and strong comparison. Neither check proves the caller supplies correct
  inputs. The theorem on digit lists does not verify parsing arbitrary bytes.
* [Server tests](../tests/server/range_checks.py) enumerate 1,089 ordered pairs per
  listener with an independent set of requested positions, plus malformed
  inputs, large numbers and 195 split-write schedules. [Client tests](../tests/client/range_client_checks.py)
  cross all nine pairings and inject inconsistent responses. TCP can
  coalesce writes. Rattle execution here uses rustc compatibility mode.

[Recorded results](../evidence/ranges.log) include the proof controls and
wire tests. Reproduce with `./verify.sh compat` or from a built tree with

```sh
source env.sh
bash evidence/check-ranges.sh
bash verification/prove.sh
bash evidence/check-antt.sh
python -m tests.server.range_checks
python -m tests.client.range_client_checks
python evidence/check-range-order.py
```

Machine-level proofs of arithmetic, parsing, aggregation, actual data writes,
and the full client publication path are open. So are larger and mutable representations,
multipart handling, cache assembly and native Rattle verification.

## When the order of members matters

For a representation with 130 octets, compare these GET requests.

| Range value | First two positions | Origin result |
|---|---|---|
| `bytes=0-0,64-64,128-128` | 63 missing octets | 206 for 0–128 |
| `bytes=0-0,128-128,64-64` | 127 missing octets | 200 with all 130 octets |

Both request the same three positions. This single-pass policy commits to
ignoring Range at the first excessive gap. It never reconsiders a prefix.
The threshold and the order dependence are local policy. The first row
illustrates why a response-size bound alone gives little assurance about
efficiency. Three requested bytes yield 129 content bytes.

[RangeMerge](../lean/RangeMerge.lean) defines proximity using a pair of
actual byte positions. For nonempty intervals this is equivalent to the two
endpoint tests. The recursive model consumes the earliest member first by
storing lists in reverse wire order. A successful result is exactly the hull
of the requested positions, with an empty sentinel when none are selected.
For a nonempty list of k members the size is at most the representation length
and at most the sum of clipped member lengths plus 63 × (k − 1).
This latter bound applies only to a successful merge. Returning 200 can
transmit the entire representation regardless of the selected byte count.

Run `bash evidence/check-ranges.sh` and
`python evidence/check-range-spans.py compat` after sourcing env.sh.
The second command changes only the fixture and length literals in isolated
builds. It independently enumerates positions after every prefix, checks
the response and reads a second full response through EOF. The
[recorded run](../evidence/range-spans.log) uses rustc for the third port.
Omit `compat` for the native build. The live tests sample implementations.
The Lean theorem concerns normalized members in a model.

## Equivalent requests for the tail

The [nginx examples](../evidence/TESTS.md#auditing-the-upstream-citations)
led to a second property. For n > 0, k > 0 and a = max(0, n − k),
`-k`, `a-` and `a-b` with b ≥ n − 1 select identical octets. This holds
even when k exceeds n. Zero is special. For n = 0 and k positive the
slices still agree, but the suffix is satisfiable while the open-ended
range is unsatisfiable. [tailForms and tailBytes](../lean/RangeMerge.lean)
separate interval equality from the protocol decision. The larger fixture
checks each k from 1 through 132 in four forms, including a last position
at the end and one past the end by 1,001 positions.
