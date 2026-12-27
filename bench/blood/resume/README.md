# Can a Blood worker resume without repeating either job?

[#291](https://github.com/davidfowl/wirelab/issues/291) · [Connection policy](../../../spec/CONNECTIONS.md)

A request line can arrive a letter at a time. Each time a worker
runs out of input it saves the prefix. On its next visit it searches
that prefix for the last line feed. Try doing both jobs once.

## Expected behavior

RFC 9112 [§2.1](https://www.rfc-editor.org/rfc/rfc9112#section-2.1)
defines the head and [§9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires replies in order. The work and timing bounds are local.
Each suspension must preserve the exact bytes and the line offset.
A pipelined head starts at offset zero. Keep one head deadline with
the existing credit for time queued for a worker.

The [build](build.py) applies the historical [64-bit cursor](../../../tests/server/partial_heads/cursor/)
and [rounded buffer](../../../tests/server/partial_heads/size/) together to
the public example at 7780e93a, in temporary directories only. Read
the earlier comparisons for the pinned nginx buffer and parser
precedents. The cursor belongs to the connection. A worker moves a
power-of-two allocation up to the larger of 64 bytes and twice the
prefix length. Otherwise it copies into the smallest such block.
Count explicit copies at suspension separately from allocation,
growth and the parser's own work. Count backward LF comparisons
separately from forward byte checks. The larger slot also costs
ordinary clients that never suspend with a partial head.

Before considering adoption, require no second handoff copy within
a head, no backward search in an earlier read, correct replies over
all existing splits, and prompt service alongside 160 incomplete heads.
Keep the one-second probe limit. Look for lower fragmented CPU without
a loss in ordinary GET throughput or p99 on shared or separate CPUs.

## Which costs changed?

[Four diagnostics](events.jsonl.gz) each suspended 1,094 times with
new input. The driver waited for each exact saved prefix before
sending more. It checked every reply including a following GET.
For the 8,192-byte field the driver placed the cuts at buffer
boundaries so a cut can fit in one receive. Replay rejects a split
across multiple positive reads. The original six-cut schedule still
exists in the [cursor experiment](../../../tests/server/partial_heads/cursor/).

| Input | Suspensions | Backward comparisons, stock → combined | Bytes copied at handoff, stock → combined | Peak saved capacity, bytes |
|---|---:|---:|---:|---:|
| 38 bytes then 1,024 letters | 1,025 | 527,872 → 4 | 563,750 → 38 | 1,062 → 2,048 |
| Several lines by byte | 50 | 374 → 3 | 1,275 → 1 | 64 → 64 |
| Maximum field | 13 | 32,440 → 6 | 49,275 → 35 | 8,233 → 16,384 |
| Two heads sharing a write | 6 | 25 → 20 | 217 → 41 | 64 → 64 |

The slot grew from 376 to 384 bytes, or 4 KiB across 512 slots.
A full block grows **before** the final receive reports no bytes.
At 8,192 bytes the worker had already reserved 16,384. All other
costs being equal, retaining that capacity for 512 such partial
heads would cost another 4 MiB over 8,192 each. The visible capacity
is neither total allocation nor resident memory.

Both altered builds returned all the expected replies. Forgetting the
offset on entry increased the maximum-field comparisons from 6 to 42.
Replacing transfer with copy brought back all 614,517 handoff bytes.
[Tests](test_resume.py) substitute the actual altered traces into the
candidate and require rejection for the right reason.

The [plain examples](guards.log) served another client with 160 heads
unfinished, preserved 130 pipeline splits, kept the worst probe with
32 trickling clients under one second, and passed the existing deadline
check on 16 connections. The 160-head guard uses a two-second socket
timeout and reports elapsed time from the first slow connection.
Its two samples do not establish a speedup.

## Limits and independent checks

The [handoff proof](../../../tests/server/partial_heads/Handoff.lean)
covers exact saved bytes and a conditional no-second-copy result after
compaction. This assumes successful storage, exact backing for powers
of two, modeled growth and arithmetic in range. The
[cursor proof](../../../tests/server/partial_heads/cursor/Cursor.lean)
covers valid cuts assuming an extension skips no LF. The diagnostic
checks saved bytes against the actual writes and saved offsets against
a full independent prefix search. It ignores wakes with no new bytes.
Neither proof verifies the compiler or allocator. Whole-head detection,
forward checks, parser visits and internal copies during growth still
cost work. These results cannot establish single-pass parsing.

Reviewer `handoff_model` reran both Lean files and the four diagnostic
executables from a separate checkout of e5c9cbef. The uncompressed
events matched byte for byte. Their substitutions exposed gaps in
first-copy, capacity and layout checks. Replay now checks those values
for this toolchain and schedule, and checks the bundled capture against
the independent digest. A fresh capture with consistently replaced
binary identifiers can still pass. The reviewer reused the binaries
and did not repeat the build, socket guards or timing.
