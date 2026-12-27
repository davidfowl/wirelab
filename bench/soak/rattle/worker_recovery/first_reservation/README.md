# Is the first fixed-body reservation enough?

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
