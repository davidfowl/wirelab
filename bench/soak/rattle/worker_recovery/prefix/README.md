# Can two shared prefixes avoid worker-local growth?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Previous compact trial](../compact/) · [Borrowed full bodies](../pool/)

## Decision before measurement

Keep the application API that owns each request. Preserve RFC 9112
§§6.3, 7.1 and 9.3 body framing and successor checks, admission before
Continue, one grant through all pauses and output, the 10% quiet
growth check, both peak allowances, each GET deadline and client
progress. Compare exactly the same prefix allocation strategy with
zero or two idle slots. Keep fixed and tiny cases as controls.
Any miss leaves the change experimental.

Only a chunked upload charged 4 MiB can use a staging vector.
Wait for actual bytes past 8 KiB. Try to pop one empty vector from
the shared budget, with a single nonblocking lock attempt. On any
miss allocate outside the lock. Park the vector with its connection.
Copy a completed medium body to an exact owned vector or promote
to the final charge on actual overflow of the 258,048-byte stage.
Only then clear and try to return the prefix before dispatch. A
contended or full cache discards the vector. No worker waits for
another worker to finish a body. Allocation and copies still cost
time. Compare hit counts, conditional storage bounds and actual
resident memory separately.

## Which transfers own each allocation?

In the [disposable collector](cache.patch), `compact_upload` takes
one prefix when actual chunked payload first exceeds 8,192 bytes.
The [pinned lock](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/src/sync/mutex/at_once.rt#L15-L24)
is tried once. A miss goes straight to allocation, even if another
worker owns a full cache. The vector moves with the paused upload
through [the existing worker handoff](../../../../../src/rattle/src/room.rs).
Neither a direct read that fits nor an empty read can acquire another
prefix. `detach` copies into the final vector outside the lock,
then clears the old vector. The lock protects only the idle list.
A nonblocking lock attempt does not bound time for allocation, drop,
a copy or the unchanged [last refund](../size_class/refund.patch).

For successful requests, `collect_into` detaches once at medium
completion if it did not detach on earlier promotion. A completed
258,048-byte request owns a distinct vector, even though its capacity
equals the prefix capacity. The end of collection prevents a second
return. A failed or abandoned upload can drop its prefix without
offering it back. Counts only balance for the successful schedules
tested here. No shared prefix reaches the handler.

[Prefix.lean](Prefix.lean) assumes a validated charge, a monotonically
growing payload and exact requested vector capacities. The collector
recognizes the stage by capacity, so rounding could break the argument.
A buffered append sees at most 8 KiB. A direct append in this range
must fit, so neither path skips the prefix. `accumulate` proves the
counts across one append. `complete` accounts for the return on
medium completion. Replaying the actual lengths uses those same
counts, including a prefix returned **before** its final terminator.
The list lemma assumes faithful copying. The proof does not verify
the compiler, the vector operations, socket handling or ownership
transfer in the worker implementation.

With a 32 MiB body budget the eight active 4 MiB grants and two idle
slots permit **2,580,480 additional payload bytes** at peak, including
overlap with owned copies. Two idle prefixes alone can retain 516,096
bytes. The previous compact patch asked for 16,384 slots at 8,193
chunked bytes. Both new builds can hold 258,048 there while parked.
The unchanged fixed path can hold all 4 MiB at that point. The bound
covers prefix capacity only. It excludes metadata, allocator retention,
other temporaries and RSS.

The [TLC model](model/Prefix.tla) checks three finite jobs with
two grants, zero or two idle slots, one optional park per job and
nondeterministic cache miss or discard. It explores 296 and 1,050
states respectively. [Six faults](model/check.py) expose early
return, another take on resume, credit returned on resume, excess
idle storage, a false save and waiting instead of falling back.
The first five violate invariants. The last can leave a job stuck.
Weak fairness of aggregate progress assumes an enabled step eventually
runs, and all bodies can complete. No deadlines, scheduler fairness,
byte copies, allocator behavior, cancellation or per-thread atomics
are modeled. Codex `root` independently reproduced the initial Lean
and TLC checks at 0c6e5dc2, before the per-length projection was added.
