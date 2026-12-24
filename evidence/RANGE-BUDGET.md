# What the first CVE screen missed

The initial five signal groups could find framing errors but had no signal
for range selection. Both records below were already in the pinned archive.
The revision adds a sixth signal to [inventory.py](inventory.py). This change
was informed by the two records, so finding them again is a regression
check. Measuring recall would require a separate held-out set.

## Resource amplification

The [CVE Program record for CVE-2011-3192](https://www.cve.org/CVERecord?id=CVE-2011-3192)
describes excessive memory and CPU use in Apache's byterange filter.
Its narrative identifies 1.3.x, 2.0.x through 2.0.64 and 2.2.x through
2.2.19. The structured product and version fields in this snapshot say
`n/a`. Relying solely on machine-readable product names would lose the
affected component. The pinned [current Apache comparison](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/modules/http/byterange_filter.c#L460-L486)
has separate limits on ranges, overlap and reversals. We did not inspect
the historical patch or run an affected server.

[RFC 9110 §17.15](https://www.rfc-editor.org/rfc/rfc9110#section-17.15)
describes the disproportionate work that many small ranges can cause.
Our extra policy gives every nonempty member a cost of one, including repeats
and unsatisfiable members. Empty elements consume a separate allowance.
Both limits are 16. Any excess makes this origin ignore Range. The alternative
of emitting one part for every member could repeatedly send the same data.

[RangeBudget](../lean/RangeBudget.lean) proves exact accounting, the
over-limit decision and containment of all requested positions in the
coalesced interval. The oneRepresentation theorem bounds the content bytes
of that single interval by the representation length. The model abstracts
from the permitted gap check. When that check fails the server returns the
entire representation, which has the same upper bound. It excludes response
headers, allocations, connection lifetimes and concurrent requests.
[AnTT beyondQuota](../antt/src/Lib.antt) counts nonempty members against
an arbitrary slot list and checks that one more forces full-body fallback.
The budget abstraction assumes eligible, satisfiable members.

The [controls](check-range-budget.py) change the limit to 17 in an isolated
C# build and in the model. With 17 copies of the first byte, the local
fixture changes from a three-byte 200 to a one-byte 206. Tests on each side
of the cutoff distinguish this from always ignoring the header. This detects
a policy regression even though this example uses less bandwidth.

## Integer bounds

The [CVE Program record for CVE-2017-7529](https://www.cve.org/CVERecord?id=CVE-2017-7529)
reports a range-filter integer overflow affecting nginx 0.5.6 through
1.13.2 with potential information disclosure. The metadata does not identify
a decimal accumulator as the cause. The pinned [current nginx comparison](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_range_filter_module.c#L360-L396)
checks aggregate lengths as well as endpoints.

[RFC 9110 §14.1.2](https://www.rfc-editor.org/rfc/rfc9110#section-14.1.2)
requires anticipating large decimal numerals. We need two distinct properties.
First, conversion must preserve the clipped value without overflowing even
before the next clip. For a resource up to 16 MiB, RangeBudget.intermediate
bounds ten times the capped accumulator plus a digit below signed Int32's
limit. The [range proof](../lean/ByteRanges.lean) lifts clipping to an
arbitrary list. Second, the original order must survive independently for
validity checking. See [DecimalOrder](../lean/DecimalOrder.lean).

A changed cap of n − 1 maps an out-of-bounds start to the last valid byte.
Both the exact endpoint and a 4,000-digit start changed from 416 to 206 in
the rebuilt local C# server. The last legal start still worked. This is a
synthetic endpoint error. It demonstrates the importance of reserving n
as a sentinel, without recreating the historical defect. There is no AnTT
arithmetic proof, proof of native address calculations or evidence of
historical prevention.

## Reproduce

Run `python evidence/check-range-budget.py`, `python -m tests.server.range_checks` and
`bash evidence/check-antt.sh` after building the direct targets and sourcing
env.sh. The [recorded checks](range-budget.log) run only on project code.
[Record metadata](record-sources.json) retains the publication identifiers
and the digests of both original records. Neither case is closed.

[RangeMerge](../lean/RangeMerge.lean) adds the prefix gap check omitted by
the hull abstraction. See the [order-sensitive examples](../spec/RANGES.md#when-the-order-of-members-matters)
and [larger fixture results](range-spans.log). This is a model proof plus
live sampling. There is no verified resource accounting for a whole process.
