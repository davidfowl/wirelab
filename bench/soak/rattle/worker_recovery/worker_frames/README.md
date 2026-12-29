# How much of the quiet growth comes from the download callback?

**Smaller worker stacks helped quiet memory, with lower delivered
progress in every pair.** Quiet growth failed on six of eight
staged and one of eight shared starts in the complete orders. An
earlier observation failed after the staged start also missed
growth. Leave #257 open. Keep the listener and benchmark unchanged.

See [reproduction and interruption details](BUILD.md).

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

## Results from the two complete orders

Each pair below is **staged / shared**. All use 64 workers, three
periods of eight uploads at 4 MiB, eight planned refusals per
period and 20 clients each making two GETs per period. [Joint](joint/)
starts the GETs during upload work. [Split](split/) delays them
until upload replies complete. Disable changes huge page eligibility
only for the listener process. Forward repeated the interrupted
order after the independent reverse completed.

Read the quiet figures as first → last in KiB. The original
check still compares **both** later measurements against the first.
Band counts are total present 4 KiB pages at the last cut in the
[65-page windows](../guarded_residency/) including the page of
the worker's blocked poll. A miss means over 10% growth. No
observed peak exceeded startup plus 64 MiB.

| Order | Work | Policy | Staged quiet | Shared quiet | Band pages | Miss |
|---|---|---|---:|---:|---:|---|
| Forward | Joint | Inherit | 2612 → 2940 | 2476 → 2328 | 266 / 133 | Y / N |
| Forward | Joint | Disable | 2624 → 3012 | 2288 → 2684 | 247 / 147 | Y / Y |
| Forward | Split | Inherit | 2532 → 2712 | 2284 → 2368 | 228 / 127 | N / N |
| Forward | Split | Disable | 2568 → 2980 | 2248 → 2332 | 282 / 123 | Y / N |
| Reverse | Joint | Inherit | 2584 → 4904 | 2240 → 2312 | 252 / 135 | Y / N |
| Reverse | Joint | Disable | 2640 → 3008 | 2240 → 2336 | 311 / 139 | Y / N |
| Reverse | Split | Inherit | 2528 → 2824 | 2216 → 2260 | 262 / 123 | Y / N |
| Reverse | Split | Disable | 2548 → 2716 | 2292 → 2276 | 244 / 123 | N / N |

At least one worker reached the seventh page in each staged
process, versus the fourth in each shared process. Compute this
as the maximum non-null mask bit length in the three cuts.
By the final cut, workers whose read counters had already advanced
at the first cut and advanced again accounted for **23 to 60**
additional present pages with the original callback and **zero**
with the shared one. `activity` in [replay](replay.py) shows each
later cut relative to the first, in order of new reader count
and added pages, returning reader count and added pages, pages
gained with no read advance, then lost pages. A read can be a
probe. One shared split middle sample gained four pages with no
read advance, so reading alone cannot identify stack activity.

The [remaining shared miss](joint/first/disable/quiet.jsonl) went
from 2,288 to 2,664 to 2,684 KiB. Twelve new readers accounted
for 24 pages. Worker mappings grew by 96 KiB. Anonymous `nh`
mappings outside those workers with virtual lengths divisible by
2 MiB grew by 252 KiB and other `nh` mappings by 48 KiB. Even
crediting every extra worker page leaves 52 and 72 KiB over
the whole KiB limit. No single separate 2 MiB region held more
than 52 KiB at any quiet cut. The shared miss came without huge
pages. The grouping cannot identify allocator objects.

## Progress and cost

Full active server CPU is in ms per upload, including GETs.
Driver CPU and runnable wait are summed separately in ms over
all three active periods. Replies/s uses the active window,
excluding quiet observation and settlement.

| Order | Work | Policy | Server CPU | Driver CPU | Driver wait | Replies/s |
|---|---|---|---:|---:|---:|---:|
| Forward | Joint | Inherit | 33.11 / 42.16 | 513 / 891 | 256 / 301 | 178 / 113 |
| Forward | Joint | Disable | 60.56 / 49.61 | 779 / 1130 | 354 / 230 | 105 / 98 |
| Forward | Split | Inherit | 58.23 / 76.18 | 780 / 1204 | 281 / 193 | 98 / 68 |
| Forward | Split | Disable | 45.24 / 43.60 | 750 / 916 | 246 / 207 | 100 / 97 |
| Reverse | Joint | Inherit | 47.30 / 52.65 | 672 / 859 | 423 / 365 | 124 / 111 |
| Reverse | Joint | Disable | 35.03 / 40.84 | 517 / 791 | 253 / 272 | 169 / 124 |
| Reverse | Split | Inherit | 68.04 / 53.92 | 781 / 1739 | 380 / 390 | 85 / 57 |
| Reverse | Split | Disable | 39.44 / 68.76 | 777 / 1123 | 276 / 234 | 109 / 68 |

All 2,304 replies, 384 planned refusals, credit recoveries and
stops passed. Highest observed RSS was 37,364 KiB. Slowest
small GET rose from 211.57 to 596.93 ms across the two orders.
The shared build used more driver CPU in every pair. Its active
server CPU rose in five pairs. Even before the first split GET,
server CPU per upload with inherited settings went from 48.912
to 68.635 ms forward and from 58.883 to 38.636 ms in reverse.
These variations precede use of the table. Matching the number
and size of application writes cannot guarantee the same client
wakeups. Next isolate delivery cost with a separate bounded
receiver observation and account for ordinary retained pages
on unchanged workers. Do not replace the original rates.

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
can matter. No additional cut failed in this separate calculation. Keep
the original verdicts. Pages may be shared with other objects. Heap metadata,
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
The [split workload model](../fixed_phases/README.md#evidence-and-limits) covered 399
states and rejected early and missing release. Their existing
bounds and fairness assumptions apply. No inference about
allocator or scheduling fairness follows.
