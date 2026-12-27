# How much of the quiet growth comes from the download callback?

## Expected behavior before measurement

Keep [the full stage](../fixed_stage/) and both fixed schedules
from [§678](../first_reservation/). Isolate a user of the worker
stack in the native Rattle diagnostic. The per-response scratch
block is 16 KiB. Replace it in a disposable adapter with one
immutable pattern of 16,634 bytes per process. Keep RFC 9112
§6.3 framing, exact content and all writes of at most 16,384
bytes including the last partial one. A response must continue
to own its data if the other writers finish first.

Expect fewer resident pages on workers serving downloads.
Keep the original checks on whole-process quiet growth (10%),
observed peak (startup plus 64 MiB), credit recovery, progress,
deadlines and shutdown. Separate active server CPU, replies per
active second and driver scheduling. Account for any extra cost
on the paths that do not download. Check the other large frames
for comparison. No shipping or workload changes.

## What the change costs

The [unchanged callback](https://github.com/davidfowl/wirelab/blob/426c7185/src/rattle/checks/soak.rs#L6-L22)
fills a local block before each call. The [new adapter](shared.patch)
prepares one vector on the main thread before binding the server,
using `16,384 + (251 − 1)` bytes of data. That changes cold startup
cost and may raise the first quiet reading. A process serving only
small echoes or uploads still pays for the table. Only downloads
clone the shared owner, so the captured bytes live through the
final write or an early return. The vector has no mutable aliases
after initialization. Concurrent streams each retain their own
offset, length and reference. We still pay reference counting
and closure allocation. This adapter technique requires repeatable
content and does not generalize to arbitrary handlers.

[Pattern.lean](Pattern.lean) checks the same positive width
`min(16384, size - at)` at each step with bytes left. For each
position i, looking up `(at % 251) + i` gives the same byte as
`(at + i) % 251`. No access passes the last byte of the table.
Block index 40 uses that last byte. The caller advances by the
same width after each successful write and propagates failure
immediately. The arithmetic assumes the source loop, a correctly
initialized table and standard integer, slice and shared ownership
semantics. It does not prove the compiled loader or writer.

[frames.py](frames.py) reads explicit stack subtractions at two
named entry points from both pinned x86-64 binaries. In the
download callback the subtraction fell from 16,392 to 40 bytes.
In [finish_output](https://github.com/davidfowl/wirelab/blob/426c7185/src/rattle/src/phase.rs#L188-L205)
both subtract 8,280 bytes, including space for the 8 KiB discard
buffer. The stack figure excludes register pushes and calls.
Worker high water depends on nested calls, where the frames
fall on page boundaries and what each worker has done before.
The observations cannot identify a particular resident page
with a local variable.

Several changes occur together. The new download performs much
less per-byte work, uses a different closure, and touches a shared
owner. Changes in CPU cost, scheduling and worker coverage can
therefore influence the observations independently of frame size.
These diagnostics keep the listener, staged body cap and idle
worker synchronization unchanged. They do not replace the
original memory gate or qualify a deployment.

## Could a higher baseline alone hide a miss?

The initialization places 16,634 bytes in a contiguous allocation.
[Headroom.lean](Headroom.lean) bounds the payload range alone by
six pages even for a start at offset 4,095. To test a favorable
denominator, subtract 24 KiB from both the first and each later
quiet reading in a **separate** calculation. If the readings
are a and b in KiB, the adjusted miss condition is
`10 * b + 24 > 11 * a`. A rise of a few KiB near the threshold
can matter. No observed pass or failure changes in the original
verdict. Pages may be shared with other objects. Heap metadata,
size-class placement, reference counting and scheduling can
change more than this constant amount.

## Boundary and ordering controls

The [one-worker wire checks](controls/downloads.jsonl) each ran
a 4,112,385-byte GET in a fresh process. Both returned the exact
repeating bytes with a matching Content-Length, EOF and clean
stop. The single sending worker in each made one 81-byte header
send, 251 full body sends (covering every starting offset) and
one final one-byte send. We kept positive TCP offers and returns
from strace. A short send or a different header length would
fail the shape check here even if the peer eventually received
the right bytes. The rule describes this host trace. RFC 9112
does not require a particular syscall shape.

[Mutations](test_frames.py) show the distinction. Moving a byte
between the last two writes fails even with unchanged total
length. Repeating the first block at every offset passes the
width check while changing the first byte of block two. This
is why the live check compares every byte. The Lean proof also
fails when the formula loses the starting offset.

The [ten upload controls](controls/stage-trace.jsonl) still met
the original staged read and map checks including both sides
of 262,144. Both one-worker timeouts preserved the last waiter.
Two workers showed one full 4,608 KiB unmap. Credit returned
in all four parked schedules. This comparison uses identical
idle and client synchronization. The [idle model](../idle_return/model/)
repeated 103, 59 and 89 states plus its two counterexamples.
The [split workload model](../fixed_phases/model/) covered 399
states and rejected early and missing release. Their existing
bounds and fairness assumptions apply. No inference about
allocator or scheduling fairness follows.
