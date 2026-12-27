# Is the first fixed-body reservation enough?

**Keep the final reservation.** Removing it doubled the mapped
space for the 262,145-byte control and three 300,000-byte controls.
It did not prevent the larger 4 MiB workload from failing the
quiet limit. Leave the shipping implementation and #257 open.
See [build and replay](BUILD.md).

## Expected behavior before measurement

Keep both [§672](../worker_spans/) diagnostics and the original
driver verdicts. Add one disposable Rattle variant. As in
[§657](../fixed_stage/), after a successful read of fixed content
reserve at least 256 KiB only when at least 16 KiB have arrived,
the declared length is 256 KiB through 4 MiB and capacity is
still below 256 KiB. Let ordinary growth handle every later read.

The first reservation should avoid the medium allocations
associated with the larger resident amounts in separate 2 MiB
mappings. It might also restore the ordinary excess capacity near
the final length. Keep maximum RSS at startup plus 64 MiB,
both later quiet readings within 10% of the first and every
credit, checksum, progress and stop check. Compare active server
CPU separately from driver scheduling. No shipping changes.

## What changed with 4 MiB uploads

The [concurrent](joint/) and [split](split/) schedules use 64
workers, three periods of eight full uploads, eight rejections
and 20 pairs of GETs per process. Only the split control waits
for the last upload reply before starting GETs. Inherit and
Disable refer to the listener's huge page eligibility. Read
each triple as **guarded / initial / staged**. All three builds
guard the last waiter. Only the last two change body growth.

Each Largest column value is the highest quiet resident amount
in any single 2 MiB anonymous `nh` mapping outside the worker
mappings, in KiB. Miss refers to either later quiet sample.
Server CPU is active process ms per upload including GETs.
Driver wait sums runnable time over the active periods in ms.
The last column is checked replies per active second.

| Order | Work | Policy | Largest | Miss | Server CPU | Driver wait | Replies/s |
|---|---|---|---:|---|---:|---:|---:|
| First | Joint | Inherit | 456 / 60 / 52 | Y / Y / Y | 39.18 / 43.08 / 45.61 | 297 / 417 / 316 | 147 / 92 / 150 |
| First | Joint | Disable | 48 / 64 / 60 | N / N / Y | 50.44 / 68.76 / 50.02 | 467 / 539 / 385 | 129 / 94 / 119 |
| First | Split | Inherit | 56 / 68 / 68 | N / N / N | 101.93 / 69.50 / 41.26 | 379 / 365 / 330 | 68 / 61 / 129 |
| First | Split | Disable | 460 / 64 / 60 | N / N / N | 66.23 / 50.38 / 43.68 | 397 / 251 / 277 | 78 / 102 / 114 |
| Review | Joint | Inherit | 456 / 64 / 60 | Y / Y / Y | 28.34 / 46.66 / 48.36 | 279 / 363 / 572 | 225 / 114 / 98 |
| Review | Joint | Disable | 52 / 68 / 60 | N / Y / N | 48.08 / 69.01 / 60.23 | 505 / 715 / 602 | 109 / 96 / 81 |
| Review | Split | Inherit | 416 / 64 / 56 | Y / N / N | 52.62 / 55.70 / 45.33 | 312 / 299 / 234 | 129 / 100 / 153 |
| Review | Split | Disable | 420 / 56 / 60 | N / N / N | 65.32 / 66.21 / 58.54 | 386 / 293 / 278 | 80 / 64 / 83 |

All 3,456 replies and 576 planned refusals, stops and credit
checks passed. The slowest small GET took 409.90 ms. The highest
observed RSS was 40,084 KiB. Each policy missed three of eight
starts on quiet memory. The split guarded reverse miss was
**only at the middle sample** (2,568 → 2,984 → 2,612 KiB).
Each order and [replay](replay.py) exited 1. The original §672
archive still misses eight of 16.

The full stage used less server CPU through the split upload
replies than initial alone in all four comparisons. Inherited
CPU fell from 51.275 to 31.600 and from 43.106 to 36.617 ms per
upload. Disabled fell from 38.756 to 34.424 and from 51.980 to
46.518. Only the inherited results survived removing any one
paired period. In those same inherited runs with concurrent GETs
the full stage used **more** CPU in both orders. Neither increase
survived that check. Same-host order effects, reader selection
and scheduling remain uncontrolled. The vector arithmetic below
gives no reason to expect a final cap on this length.

## A narrower target for recovery

The [first](first-regions.jsonl) and [reverse](review-regions.jsonl)
scans found no single 2 MiB mapping of the kind above exceeding
68 KiB resident on either changed build. Guarded reached 416 to
460 KiB in five starts, but only 48 to 56 KiB in the other three.
The large mapping seen on all eight guarded starts in §672 is
therefore intermittent. These snapshots cannot identify the
object in a mapping or follow it across merges.

All six misses on the two changed builds occurred with concurrent
GETs. In every case net growth in the worker mappings alone was
large enough to cover the excess. For example, [in review](joint/review/inherit/quiet.jsonl)
initial grew from 2,676 to 3,000 KiB. That is 57 KiB beyond the
integer limit. The [poll bands](joint/review-bands.jsonl) added
308 KiB. Of 77 new pages, 30 were on workers with no previous
read bytes and 47 on returning readers. On the staged build the
excess was 58 KiB and the bands added 356 KiB (66 new-reader
and 23 returning-reader pages). The much larger guarded miss
also acquired a 2,048 KiB anonymous huge page. Even crediting
all its worker mapping growth leaves 2,169 KiB over.

This arithmetic leaves the first cut fixed. An actual change
can reduce the starting RSS too, lower the allowed growth and
change scheduling. Poll bands include more than live frames,
and read counts assume the same task roster throughout. Next
keep the staged capacity rule and isolate stack use by returning
readers versus new readers during concurrent work. Keep the
same limits, both orders and the split control.

## Why a one-byte change matters

The [patch](initial.patch) takes only the first reservation from
[the staged rule](../fixed_stage/stage.patch). Keep RFC 9112
§§6.3, 7.1 and 9.3 framing and connection reuse. Leave direct
read offers, actual content accounting, deadline extension,
chunked handling, parked requests, rejections and the callback
untouched. A failed or parked read cannot trigger this extra
reserve. A direct resize can still grow the vector before a park.

[Initial.lean](Initial.lean) bounds the new request by the fixed
length and 16 times the content already present, assuming length
fits existing capacity. Once the post-read reservation succeeds,
a nondecreasing capacity prevents a second request. These bounds
do **not** limit later ordinary resizing to the declared length.

The pinned [reserve_exact implementation](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/third_party/rust/alloc/src/vec/growing.rt#L15-L36)
requests precisely the needed vector capacity. Assume the growth
rule of [make_room](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/third_party/rust/alloc/src/vec/buffer.rt#L173-L207)
for later non-shrinking byte extensions, bounded by 65,536 bytes.
Under those assumptions, once capacity is 256 KiB the only possible
larger capacities through the 4 MiB limit are 512 KiB, 1 MiB, 2 MiB
and 4 MiB. The full stage's final rule requires capacity strictly
between half the total and the total. For a **4 MiB** fixed body,
none of those capacities qualifies. Thus the cold workloads alone
cannot discriminate the two reservation policies. Execution
costs may still differ. The proof covers the arithmetic of one
step, conditional on these inputs and the modeled resize rule.
It does not prove compiler behavior, allocation placement or RSS.

The [direct controls](controls/initial-trace.jsonl) use fresh
single-worker processes. Pause after 16,383, 16,384 or 32,768
payload bytes. Check available credit on another connection and
check a second pause for the 16,384-byte prefix. Resume the first
connection, check body length and sum, full credit on that socket,
ordered shutdown and EOF. Keep the 258,048-byte case, the three
chunked controls and the fixed lengths either side of 256 KiB.
The [read model](../fixed_stage/Stage.lean) checks each positive
fixed read offer, including the 8 KiB resets on resumption.

| Fixed length | Prefix | First mapped unit | Later remap |
|---|---|---:|---:|
| 262,144 | 16,384 | 512 KiB | None |
| 262,145 | 16,384 | 512 KiB | 512 KiB → 1 MiB |
| 300,000 | All three | 512 KiB | 512 KiB → 1 MiB |

For these lengths, filling one byte past the initial capacity
calls for a vector of 524,288 bytes on ordinary doubling. The
[allocator's mapping calculation](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc/growing.rt#L55-L78)
rounds a resized block plus offset and alignment up in 512 KiB
units. An exact 524,288-byte request with a header cannot fit
one such unit. In each of the four larger fixed cases, the
observed successful remap agrees with needing two. A different
allocation or reuse of kept room could produce a different trace.
The syscall spans cannot identify the object or how much of
that virtual address range is resident.

The full stage had [no such remaps](../fixed_stage/controls/stage-trace.jsonl)
on those four fixed controls. Replay deliberately applies that
same check to the new traces under their own digest and keeps
all four rejections. The reverse mutation, relabelling the capped
trace as initial, fails the expected doubling check. The small
and chunked cases retain their original checks. One chunked
control showed a remap on both policies, outside the fixed rule.

The held variant let all four workers expire between callback
waves. The ordinary two-worker control saw one 4,608 KiB unmap
after the full upload. The one-worker control observed both
timeouts but no such unmap. The idle
TLC scopes again explored 103, 59 and 89 states with both
counterexamples. The split gate covered 399 states and caught
both early and missing release. Their
[assumptions](../fixed_phases/) remain unchanged. No new
synchronization was added. These checks cannot ensure eventual
allocator cleanup for every worker.

[Tests](test_initial.py) also reject losing a remap, moving it
too early, changing paused credit, a wrong sum, a substituted
binary and a missing comparison. The Lean counterexample catches
lowering the first threshold by one byte. Changing an unrelated
small mapping size still passes. The checks do not establish
identity for every allocation or authenticate the trace.
