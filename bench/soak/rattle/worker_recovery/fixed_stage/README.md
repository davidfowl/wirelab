# Can the first large fixed reservation avoid retaining worker pages?

**Keep the shipping implementation.** Staging cut the fixed memory
shortfall in both orders and both mixed peaks came under budget.
It still missed 6 of 10 starts, against 5 of 10 for the guard, and
increased CPU on fixed uploads. These are two disposable builds.
The [earlier shipping results](../guarded_residency/) still stand.

## Expected behavior before measurement

For [#257](https://github.com/davidfowl/wirelab/issues/257), compare
the [§650 guard](../guarded_residency/) against that same worker loop
with only a fixed upload allocation change. Keep all original growth,
peak, response, credit, progress and shutdown checks in both orders.
No barrier in the measured listener. No changes to shipping sources.

RFC 9112 §§6.3, 7.1 and 9.3 require preserving framing and ordered
reuse. Only a fixed body gives the final size here. For grants from
256 KiB to 4 MiB, request a minimum 256 KiB after 16 KiB of actual
content. Cap the last growth before a doubling would exceed the
grant. Do not change direct offers, zeroing, reads, deadline credit,
park handling, trailers, or any chunked request. Check held credit
and read widths across two pauses, and at either side of the size
boundaries. Expect fewer writes into medium worker-local pages.
The extra reservation costs space for paused bodies. Neither address
placement nor resident bytes follows from vector capacity.

## Why this one reservation

[§650](../guarded_residency/) missed both fixed and both equal-work
starts. The first equal quiet RSS rose by 680 KiB at the middle
cut with 38 readers, no huge pages, and the same total mapped size
in the no-huge-page group. Even subtracting the fresh pages around
worker poll frames left a miss of 184 KiB. The earlier [two passes](../return_credit/)
could not guarantee reclamation.

In the pinned Rattle allocator a [large block](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc.rt#L17-L22)
starts above 258,048 bytes at usual alignment. The first 256 KiB
reservation can move subsequent writes out of the worker's medium
pages. A [trim](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/local.rt#L740-L755)
considers empty local pages. It cannot reclaim live blocks or drain
a different live worker's heap. [Clearing spares](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/vacant.rt#L186-L219)
can still leave a shared spare segment. Thread-local metadata also
survives. An unmap of one large block cannot establish how much
memory a later worker will reuse.

[Earlier staging](../worker_pages/) changed which reads went directly
to body storage, the chunked path and worker activation. This
[patch](stage.patch) leaves all three alone. The [server](../../../../../src/rattle/src/lib.rs#L1329-L1396)
charges the fixed size before 100 Continue and restores a parked
body with its cursor. [Collection](../../../../../src/rattle/src/request_body.rs#L129-L156)
has both total size and accepted length after a successful step.
It can request at least 256 KiB once. If a future doubling
would exceed the total, it requests the total when less than one
maximum direct window remains. Only the original resize
initializes the offered bytes. An interrupted read cannot trigger
either extra reservation. The ordinary resize itself can still
allocate before a direct read parks.

[Stage.lean](Stage.lean) proves each additional minimum is greater
than current capacity, at most 16 times actual content and within
the fixed total. At the first crossing the prior length is below
16 KiB and the read accepts at most 64 KiB. Under exact allocation
and ordinary growth limited to the larger of double capacity and
the amount needed, the following offer then stays within the grant.
This does not bound allocator overhead, copies during movement,
or the physical capacity returned by `reserve_exact`.

[Controls](controls.py) replay actual fixed read counts through
the Lean offer model. A pause resets the window. These one-worker
probes separate header, upload and credit markers. The mapping
check uses cumulative bytes read on that worker. An unrelated
mapping of the same size at the same offset could fool it. These
measurements do not count every allocation or prove who retained a
page at a later quiet cut.

[Reproduce the build and comparison](BUILD.md).

## What changed on one worker

[Guard traces](controls/guarded-trace.jsonl) and
[staged traces](controls/stage-trace.jsonl) had the same 142 pairs
of positive read sizes and offers per arm. All 38 fixed windows
matched Lean. In the table, offsets count all positive TCP bytes
including the separate header and markers before the first 512 KiB
mapping. The fixed 16,384-byte cuts pause again after another
16,384 bytes.

| Fixed length | First pause | Guard offset | Stage offset |
|---:|---:|---:|---:|
| 300,000 | 16,383 | 139,371 | 24,683 |
| 300,000 | 16,384 | 155,787 | 16,461 |
| 300,000 | 32,768 | 210,028 | 24,653 |
| 258,048 | 16,384 | 155,787 | 155,787 |
| 262,143 | 16,384 | 155,787 | 155,787 |
| 262,144 | 16,384 | 155,787 | 16,461 |
| 262,145 | 16,384 | 155,787 | 16,461 |

All three chunked traces matched even for mappings. The first
16,383-byte prefix places the new reservation after a marker, on
resumption. The 32,768-byte prefix reaches the threshold one read
before pausing. The eligible traces show one 512 KiB map and no
remap. The smaller grants still show a mapping after resumption.
The ordinary vector may outgrow the local size class even for a
final payload smaller than that class limit.

For a separate 4 MiB upload with two workers, the recorded timeout
interval contained one large unmap, [8 MiB](controls/guarded-waits.jsonl)
versus [4.5 MiB](controls/stage-waits.jsonl). The sole waiter
skipped release in both builds. Fresh controls checked held credit
with both request orders, the one-shot timer and graceful stop.
The [guard checks](../guarded_residency/#what-the-guard-actually-protects)
still apply. A failed attempt can leave the worker asleep until
the next guest. No guarantee of eventual release. The held adapter
tests one and 64 callbacks at a time with two waves on the same
connections. It cannot prove fairness for all workloads.

The [negative checks](test_stage.py) move the crossing one byte early
in the proof, pair the earlier trace with a candidate digest, move
the shared mapping past a marker, and change credit, checksums,
offers and release sizes. These are model or replay mutations.
Changing a different mapping size by one byte still passes.
The checks do not authenticate a trace or validate the compiler.

## What the fixed memory win cost

Every fixed start still missed. The largest growth excess above
110% of first quiet fell from **812 to 75 KiB** in the first
order and **422 to 122 KiB** in reverse, taking the maximum over
both later readings. In reverse the guard's worst period was the
middle one. At that cut, subtracting even all 136 KiB of fresh
pages near poll frames left a 286 KiB shortfall. The first guard
also had 212 KiB left at its final cut. No staged fixed miss
survived this sensitivity test. That says how large the band
changes were, not that removing those pages is practical. Readers
changed in both orders, including 28 to 49 for the first guard
versus 30 to 37 for the first staged run. This does not isolate
retention on an identical set of workers.

The fixed schedule checked 144 replies per start. Server CPU went
from 7,158 to 14,695 µs/reply in the first comparison and from
11,150 to 17,811 in reverse. The staged build also delivered
fewer replies per active second in both equal-work orders,
despite slightly lower CPU per reply there. The first equal driver
spent 1,905 ms on CPU for the guard and 2,828 ms on CPU for stage.
Its time runnable but waiting fell from 676 to 452 ms. A driver's
scan, its scheduling delay, a wall-clock tail and server CPU
measure different work. Do not attribute a delay to one side
from these traces.

## All cold starts

[First](first/) and [reverse](review/) reuse the §650 schedules.
Active rates and server CPU per checked success exclude settlement.
Latency shows the worst small GET p99 and maximum. Driver numbers
are the active client thread's CPU and run-queue wait, excluding
the separate memory sampler. High is the larger of the driver and
sampler peaks. Sampling can miss short peaks. The two-second
small GET check and every memory limit remain unchanged.

| Order | Work | Build | Quiet KiB | High / ceiling KiB | Replies | /s | CPU µs/reply | p99 / max ms | Driver / queued ms | Memory |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| first | equal | guarded | 3456 → 3624 → 3684 | 46060 / 67232 | 6144 | 2219 | 585 | 51.87 / 200.94 | 1905 / 676 | Pass |
| first | equal | stage | 3072 → 3204 → 3472 | 43404 / 67240 | 6144 | 1678 | 554 | 115.04 / 345.47 | 2828 / 452 | Growth |
| first | fixed | guarded | 2524 → 3188 → 3588 | 35208 / 67236 | 144 | 202 | 7158 | 128.47 / 128.47 | 494 / 134 | Growth |
| first | fixed | stage | 2616 → 2860 → 2952 | 35416 / 67264 | 144 | 62 | 14695 | 285.40 / 285.40 | 1768 / 344 | Growth |
| first | tiny | guarded | 2296 → 2308 → 2312 | 7736 / 67232 | 144 | 1114 | 583 | 26.93 / 26.93 | 55 / 11 | Pass |
| first | tiny | stage | 2352 → 2416 → 2444 | 7868 / 67240 | 144 | 1197 | 460 | 21.13 / 21.13 | 72 / 18 | Pass |
| first | partial | guarded | 2796 → 2936 → 2984 | 33516 / 67236 | 144 | 106 | 15342 | 48.64 / 48.64 | 705 / 349 | Pass |
| first | partial | stage | 2412 → 2616 → 2612 | 35704 / 67236 | 144 | 143 | 11022 | 27.60 / 27.60 | 440 / 155 | Pass |
| first | mixed | guarded | 5056 → 7744 | 89408 / 67236 | 10991 | 881 | 1508 | 120.52 / 484.25 | 6615 / 3352 | Both |
| first | mixed | stage | 4504 → 17016 | 48568 / 67240 | 11055 | 888 | 1442 | 194.74 / 264.00 | 6409 / 3303 | Growth |
| review | equal | stage | 3028 → 3100 → 3360 | 42300 / 67236 | 6144 | 1711 | 620 | 97.73 / 501.33 | 2623 / 680 | Growth |
| review | equal | guarded | 3496 → 3740 → 4076 | 50732 / 67232 | 6144 | 2403 | 623 | 81.96 / 118.26 | 1680 / 572 | Growth |
| review | fixed | stage | 2544 → 2624 → 2920 | 34216 / 67196 | 144 | 91 | 17811 | 798.68 / 798.68 | 883 / 484 | Growth |
| review | fixed | guarded | 2664 → 3352 → 3240 | 33760 / 67232 | 144 | 112 | 11150 | 186.17 / 186.17 | 866 / 340 | Growth |
| review | tiny | stage | 2300 → 2280 → 2308 | 7708 / 67236 | 144 | 802 | 869 | 27.44 / 27.44 | 73 / 30 | Pass |
| review | tiny | guarded | 2352 → 2272 → 2276 | 7712 / 67232 | 144 | 1077 | 468 | 30.31 / 30.31 | 71 / 14 | Pass |
| review | partial | stage | 2684 → 2624 → 2380 | 30960 / 67236 | 144 | 190 | 6964 | 22.26 / 22.26 | 351 / 101 | Pass |
| review | partial | guarded | 2724 → 2696 → 2420 | 36540 / 67232 | 144 | 245 | 6223 | 21.10 / 21.10 | 261 / 98 | Pass |
| review | mixed | stage | 5148 → 9092 | 63156 / 67236 | 11959 | 952 | 1358 | 123.88 / 447.39 | 6456 / 3446 | Growth |
| review | mixed | guarded | 8648 → 18412 | 80512 / 67232 | 13751 | 1069 | 1230 | 82.45 / 671.53 | 6045 / 3557 | Both |


## Decision

Both [captures](capture.py) and [replay](replay.py) exited 1.
Across 74,060 successes there were no traffic errors. Keep the
planned refusals, cuts and resets in the raw samples. In the first
mixed pair, peak fell from 89,408 to 48,568 KiB. In reverse it fell
from 80,512 to 63,156. The staged build still missed quiet by
12,062 and 3,430 KiB respectively. Its anonymous huge pages rose by
12,288 and 4,096 KiB. The rest of its quiet growth was +224 and
−152 KiB. The first mixed run delivered slightly more successes
and used less CPU per reply than the guard. Both directions reversed
in the second run. Do not infer a speedup or use a huge-page
subtraction to pass either run.

A next experiment could use the [process-only control](../process_pages/)
on this exact pair to separate mixed page-size sensitivity from
the fixed CPU cost. The fixed misses had no anonymous huge pages.
Require the same limits on inherited settings. Keep #257, #4 and
#9 open. This checks neither sustained load nor any release decision.

Codex `root` checked [5c9266a6](https://github.com/davidfowl/wirelab/commit/5c9266a6)
in a separate archive, verified the source and binaries, and ran
the reverse comparison. Same host and binaries. The guard proof
and unchanged concurrency scopes reproduced 103, 59 and 89 distinct
idle states and 739 and 411 handover states, including their negative
controls. These models cover bounded schedules and do not establish
memory recovery, fair Linux scheduling or a CPU bound.
