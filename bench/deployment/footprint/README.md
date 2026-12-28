# What remains after returning the C# buffers?

[Does removing the first Fill call save memory on each wakeup?](first_fill/) ·
[Native AOT at 1,000 open sockets with four or 1,000 senders](conserve/) ·
[What remains on the managed heap across 1,000 zero-byte reads?](idle/) ·
[Follow-up counting pending accepts and permit waiters](accepts/) ·
[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [33 launches](trials.jsonl) · [Replay](report.py) · [Earlier comparison with nginx and Go](../smallest/)

**About 3 MiB of managed data remained after collection with 1,000
connections.** Both JIT samples had 1,000 Wire objects, no nonempty
input, partial-line or response arrays on them, and eight or ten 8 KiB
arrays in the pool. Unmodified JIT processes occupied **68–77 MiB**.
The difference matters when choosing what to optimize next.

## Which memory number should I use?

| Question | Check | What it measures |
| --- | --- | --- |
| What does returning buffers cost on the next GET? | [Native AOT against two direct-read controls and nginx](idle/prompt/) | Paired CPU, open and drained memory, dispatch and exchange p99 |
| Is an idle connection still holding its byte arrays? | [Zero-byte read and lease audit](../heap/sustained/) | Direct rentals and returns at a suspended wait |
| How long can a pending idle read hold an array? | [Three seconds on the same socket](idle/duration/) | Repeated checks of the operation and array, followed by connection reuse |
| Can a readiness report leave a full buffer pending? | [Retrying an idle read](idle/retry/) | Three [reader designs](idle/retry/common/) and a [Vigil replay](idle/retry/model.md#can-a-successful-response-hide-a-missed-wakeup) where a 200 can hide a second wakeup |
| Does a smaller suspended session save memory? | [Splitting the request loop](idle/session/) | Shallow frame sizes, allocation on split fields and the quota proof |
| What if we split after reading the fields? | [Splitting after fields](idle/session/after_fields/) | Suspended POST costs and [Vigil checks on cancellation](idle/session/after_fields/vigil/) |
| What changes when just the first byte arrives? | [Suspended readers and partial lines](first_fill/writer/reconnect/frames/) | Continuations, direct rentals, and idle reads that retained an input array |
| Does a smaller partial-line rental reduce process memory? | [The 256 → 257 byte transition](first_fill/writer/reconnect/frames/scratch/native/) | Paired Native AOT launches, including prompt GETs and late waves |
| Can the input array hold the partial line too? | [Receive-window measurements and proof](first_fill/writer/reconnect/frames/window/) | Saved rentals, whole-process costs and an extra body copy |
| What allocates on every wakeup? | [Isolate the first read and the writer](first_fill/writer/split/) | Process allocation deltas per GET on separate probes |
| Does each response need a writer tag? | [Response object size](response_size/) | Per-factory allocation and the difference on a persistent connection |
| What can a new accept retain from a disconnected client? | [After drain](after_drain/) | Direct references in suspended methods, the accept queue and graceful stop |
| Does a smaller writer always rent fewer bytes? | [Reply size boundaries](first_fill/writer/growth/) | Total pooled array lengths across the writes for one reply |
| How much should I budget after several bursts? | [Three groups, then zero peers](first_fill/writer/repeated/) | Ordinary process PSS before and after closing sockets |
| How much does connection turnover cost? | [Same GETs with 1,000 to 7,000 connections](first_fill/writer/reconnect/) | Server CPU including setup and memory after all peers leave |
| What remains after forced collection? | [Managed heap with and without peers](first_fill/writer/repeated/#what-remains-after-collection) | Estimates from diagnostic .NET 11 Native AOT builds |
| How much goes away after the last client disconnects? | [Native AOT after drain](residency/) | The same empty listener at two and seven seconds, with a separate late collection |

The smaller writer and inlined read are experiments. Their [three-byte
result](first_fill/writer/) and the two 1 KiB runs used the same native
servers. One 1 KiB run missed the memory target. A later pass leaves
that miss open. Use the ordinary measurements for capacity planning.
The GC and pool observations help explain the cost and overlap with
those same resident pages.

## Capacity matters even with four clients

[The original workload](../smallest/run.py) increases both the number of
clients and the listener limit. We added four clients on the same 1,024
slots as the 1,000-client case. Values in each cell are the two launch
orders. Process columns are Linux proportional set size (PSS) on the
**unmodified** servers. Heap columns use **separate** servers instrumented
to report GC.GetTotalMemory(false) after two forced collections.

| Open | Slots | JIT process MiB | Native AOT process MiB | JIT heap MiB | AOT heap MiB |
|---:|---:|---:|---:|---:|---:|
| Ready | 1,024 | 33.09 / 33.34 | 4.53 / 4.55 | 1.06 / 1.06 | 1.05 / 1.05 |
| 4 | 28 | 55.43 / 48.06 | 6.64 / 6.67 | 0.23 / 0.21 | 0.22 / 0.23 |
| 4 | 1,024 | 65.62 / 62.64 | 13.97 / 12.12 | 1.62 / 1.61 | 1.58 / 1.60 |
| 1,000 | 1,024 | 67.92 / 77.00 | 34.58 / 33.96 | 2.92 / 2.93 | 3.01 / 2.99 |

At four clients, configuring 996 more slots added **1.40 MiB in both orders**
to the collected JIT heap. Keeping capacity fixed and adding 996 clients
added **1.30 / 1.32 MiB**. These differences include workload history
and collector effects. They do not measure the size of a Slot object.
[RunSlots](../../../src/csharp/Server.cs) registers one worker per slot
and each can wait in AcceptAsync. [Earlier stack walks](../heap/sustained/parked/live/methods/)
found 1,024 suspended ConnectionSlot frames. Next separate pending accept
storage from the other costs of high capacity. Preserve all-slots
registration and rollback under [#233](https://github.com/davidfowl/wirelab/issues/233).

## Where the ordinary JIT process spent those pages

MiB, first / reverse order. These columns use the same **1,024 slots**.
Each mapping's integer KiB contributes once. The sum differs slightly
from the earlier process reading because Linux rounds down per mapping
and the process can move between observations.

| Resident share | Ready | 4 open | 1,000 open |
|---|---:|---:|---:|
| GC segment lower estimate | 1.25 / 1.25 | 10.21 / 6.33 | 17.49 / 17.40 |
| Stack mappings | 0.42 / 0.43 | 0.54 / 0.54 | 0.72 / 0.55 |
| Runtime and host images | 4.85 / 4.98 | 4.99 / 4.99 | 4.89 / 4.97 |
| JIT compiler image | 3.78 / 3.78 | 3.78 / 3.78 | 3.78 / 3.78 |
| Managed assemblies | 12.99 / 13.09 | 16.21 / 16.21 | 16.10 / 16.08 |
| Runtime double mappings | 2.70 / 2.70 | 5.36 / 5.40 | 5.21 / 5.37 |
| Other files | 2.81 / 2.77 | 2.83 / 2.83 | 2.83 / 2.80 |
| Unattributed, including native allocations | 4.28 / 4.32 | 21.68 / 22.56 | 16.88 / 26.02 |
| **Sum** | **33.07 / 33.32** | **65.60 / 62.64** | **67.90 / 76.98** |

[Reader](Reader/Program.cs) matches the runtime build ID and intersects
ClrMD ranges with [smaps](memory.py) sampled before starting the reader.
All 358 thread stack pointers in 17 JIT dumps matched earlier mappings.
Stack mappings can include slack or adjacent storage. Committed GC
segments exclude frozen segments. For partially covered mappings we
assign only the reported PSS that cannot fit outside the range. The
upper estimate at 1,000 clients was 44 / 32 KiB higher. These bounds
assume stable mappings and apply to the rounded counts.

The compiler image is distinct from generated code. ClrMD loader and
host code heap ranges overlapped 81 / 80 KiB at ready, 683 / 726 KiB at
four and 623 / 686 KiB at 1,000. This is an overlapping estimate. Never
add it to the table. Aliases, stubs and unused space prevent assigning
all double mappings to compiled methods. Runtime allocations outside
named images can also be in the unattributed row. **We cannot explain
the 9 MiB swing in that row**. Native AOT has no corresponding ClrMD
walk in this experiment.

## Who owns the arrays?

Before forcing any collection, the two unmodified JIT dumps showed
2,000 Wire objects each despite only 1,000 established peers. Each had
zero nonempty buffers attached. The shared pool accounted for 17 / 15
arrays of 8 KiB, or 139,672 / 123,240 bytes including headers. Another
seven / four arrays of that size had neither recognized owner. A walk
can see unreachable objects and stale pool tables. [Buffers.cs](Reader/Buffers.cs)
counts each byte array once by direct reference, without claiming liveness.

On separate probe launches with 1,000 peers the natural collection counts
were 10/1/0 for JIT and 9/1/0 for AOT in both orders (generations 0/1/2).
After explicit collection, JIT process PSS went from 77.37 to 56.09 MiB
and 78.04 to 58.13 MiB. AOT went from 31.50 to 7.31 and 36.55 to
9.35 MiB. The probe reads counters on stdin and runs finalizers between
collections. Its output and collection can themselves cost memory.
These numbers do not justify forcing a GC in the library.

For a negative control, [skip the return on idle suspension](build.sh)
while keeping the zero-byte read and teardown. The same reader then
found **2,000 arrays directly on 1,000 Wire objects** after collection,
16,432,000 bytes including headers. The initial replay wrongly required
a pooled 8 KiB array even in this control. All 2,000 were still leased.
We require a positive pool witness on ordinary JIT captures and reject
the held result when relabelled ordinary. Codex session_review reproduced
both ownership results at cd5e1968 with the same binaries in reverse
order. That control had one extra array in the pool and the ordinary
probe had ten. No independent rebuild or AOT ownership check.

## Repeat

Linux x64 6.18, four CPUs, .NET SDK 11.0.101, runtime 11.0.1, server GC,
Go 1.27.5, GNU readelf and g++. Use a private directory with room for
one heap dump at a time. Publish only reviewed aggregate JSON.
The [build](build.sh) pins the store and library to 77a253cb.
For replay alone, run the last two commands from the repository root.

```sh
source env.sh
work=$(mktemp -d)
export DOTNET_PROCESSOR_COUNT=4
bash bench/deployment/footprint/build.sh "$work"
taskset -c 0-3 python -B -m bench.deployment.footprint.run "$work"
python -B -m bench.deployment.footprint.report "$work/trials.jsonl"
python -B -m bench.deployment.footprint.report
python -B -m unittest bench.deployment.footprint.test_footprint
```

[Runner](run.py) starts one loopback store per row. Each of 25 loaded
launches serves a PUT and 150,000 warmup plus 40,000 measured three-byte
GETs. The [held client](../smallest/client.py) verifies status, length
and every byte. Four senders total, 4.75 million verified GETs including
warmup and control. Four-client runs redialled 399–402 times in the timed
window under the 100-request limit. The 1,000-client runs had zero
timed redials. TCP counts bracket every diagnostic. All 33 readiness
checks passed at the first observation in the complete run.

At 1,000 peers the unmodified JIT used 11.04 / 22.05 µs server CPU per
timed GET with client p99 158 / 380 µs. AOT used 13.52 / 12.46 µs and
307 / 230 µs. The order reversed. These short starts include shared-host
noise, omit kernel socket memory and have no simultaneous nginx control
or duplicate-stock CPU control. Keep the efficiency gates open.

## Two interrupted runs

Keep these out of the paired results.

- [Pilot](pilot.jsonl). The second JIT stock launch with four peers and
  28 slots failed its startup socket check 100 ms after the readiness dial.
  We did not capture which count differed. The repeat saves the original
  observation and allows up to two more seconds for one listener and no
  peers. It also checks non-null Wire references against the array table
  and adds four peers at 1,024 slots to match startup and 1,000 peers.
- [First repeat](incomplete.jsonl). The second JIT stock launch with four
  peers and 1,024 slots stopped when ClrMD returned an invalid object.
  We discarded the private dump, kept the reader's rejection and restarted
  the complete schedule. The reason the heap walk failed is unknown.

Both have 19 completed launches. Neither failure establishes an HTTP error.
