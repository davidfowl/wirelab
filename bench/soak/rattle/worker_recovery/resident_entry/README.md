# Can an upload leave its worker heap when it leaves the worker?

Expected behavior for [#257](https://github.com/davidfowl/wirelab/issues/257).
Compare the shipping listener after the [shutdown handoff fix](../../../../../tests/server/shutdown/quiet/transfer/)
with an isolated implementation. Start with the [shared stage and
guarded idle return](../shared_idle/). When a large upload pauses
with two to four reader widths already accepted, grow a still-local
body into the first mapped class exactly once, before publishing
the paused state. A different worker may finish the upload. The
original worker must remain able to return unused local pages.
No reservation on an empty upload. Do not change a body already
in a mapped class, small grants, or a request that never pauses.

RFC 9112 §§6.3, 7.1 and 9.3 require accurate message boundaries
and ordered reuse. Keep accepted bytes, remaining budget and parser
state together. Hold one admission charge until the response completes
or the request ends. Preserve the 16× payload capacity bound at the
4 MiB benchmark limit, with an eight-byte minimum allocation. Keep
the earlier local and mapped direct read boundaries.

Use all 64 workers, unmodified cold inputs, no extra settlement or
warmup, 32 MiB credit, first quiet sample plus 10%, startup plus
64 MiB peak, two-second small GET limit and per-client progress.
Reject on any miss. Compare both orders. Include short uploads that
cannot use the new branch, and a separate forced pause that can.
Leave the shipping listener, #323 sources and toolchain untouched.

## Which path changed?

At 9624ea8b the [session](https://github.com/davidfowl/wirelab/blob/9624ea8b/src/rattle/src/lib.rs#L1306-L1319)
parks the body, cursor and partial line together. Any worker may
resume them. The [prior shared stage](../shared_stage/) keeps a
large grant local through 32,768 bytes. A suspended body in this
range can still occupy its allocating worker's heap across a trim.
An [earlier live-object experiment](../poll_storage/) often retained
more memory by keeping one small allocation live between bursts.

In a disposable copy, [prepare_handoff](park.patch) runs after the
request has parted and before publishing the paused upload. With a
grant above 258,048, at least 16,384 decoded bytes and capacity no
greater than 32,768, request capacity min(grant, 262,144) on the same
vector. It can cost a copy of the existing prefix. The reason for
the threshold is just arithmetic. Sixteen times 16,384 is 262,144.
Even a grant one byte above the last local class can pay for a
nonlocal allocation. Preserve the old direct-read limit through
32,768, including the first read that crosses it. A buffered refill
can cross. The old append path controls further growth.

At native Rattle 3237c149, compare the
[block cutoff](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc.rt#L17-L24),
[mapping unit](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/size.rt#L23)
and [empty-page test](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/local.rt#L710-L756).
A 256 KiB capacity request can map 512 KiB. Capacity, physical
allocation and resident memory are different quantities. Other
live objects can still prevent a page return.

## What actually changed at a pause?

On fresh one-worker listeners, send Expect, wait for 100 Continue,
send the prefix, then withhold the tail until a second socket gets
a credit response. A single worker must be free to serve this probe.
For the 16,384-byte cut send another 16,384, require the same held
credit again, then finish. Check the exact checksum and length, a
full refund on a successor on that socket, EOF on both and clean
stop. The 50 ms pause permits scheduling. Wire success cannot
identify the allocator owner or force a change of worker.

The [shipping](shipping-trace.jsonl) and [candidate](handoff-trace.jsonl)
binaries used in the cold tests also ran this separate trace.
[Previous](previous-trace.jsonl) is the archived shared-stage and
guarded-return executable at 2391602a, before #338 and #339.
It is a third control for the allocation path alone. Each cell
shows the first 512 KiB map at cumulative positive TCP bytes,
including headers and probes, followed by total positive reads.
The chunked and fixed tests have 300,000 payload bytes. Small
uses a fixed 258,048-byte body.

| Prefix | Shipping | Previous | Handoff |
|---|---:|---:|---:|
| Fixed 16,383 | 190571 / 12 | 41067 / 14 | 41067 / 14 |
| Fixed 16,384 twice | 146571 / 18 | 41099 / 15 | 16461 / 20 |
| Fixed 32,768 | 210028 / 13 | 41068 / 14 | 32845 / 19 |
| Chunked 16,383 | 73846 / 14 | 41078 / 16 | 41078 / 16 |
| Chunked 16,384 twice | 90262 / 17 | 41110 / 17 | 16472 / 22 |
| Chunked 32,768 | 90231 / 15 | 41079 / 16 | 32856 / 21 |
| Small 16,384 twice | 155787 / 14 | none / 20 | none / 20 |

All 21 exchanges passed. Only the candidate showed a map at each
of the four eligible prefix boundaries. The second pause never
added a second such map. At both eligible cuts the candidate
needed five more reads than the previous build. Socket segmentation
can change this cost. A map of the same size for something else
at the same byte offset is indistinguishable. Logs omit addresses,
socket identities and payloads. The [check](paused.py) assumes
the two sockets were read in the planned order. A non-8 KiB
offer crossing the old direct limit fails in both staged builds.
An 8 KiB direct offer and an 8 KiB refill are indistinguishable.
