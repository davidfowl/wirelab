# Where does fixed memory growth remain?

**The extra growth was outside the worker mappings.** All 48
quiet cuts showed the same 256 KiB above the poll pages, zero
resident pages deeper than the old bands and 32 KiB in the
rest of the merged mapping. The bands accounted for all growth
in the mapping containing the polling frames. Six of eight quiet
misses would still fail after removing all its net growth.
The new captures cannot identify the pages in the old §663 miss.

## Expected behavior before measurement

The [§663](../fixed_phases/) middle quiet sample in the reverse
guarded split run grew by 588 KiB in anonymous mappings marked
`nh`. Even allowing all fresh pages from the 65-page worker bands
left 246 KiB over the limit. That archive has no observations of
the rest of the mappings. Use new processes and both existing
diagnostic builds. Keep the fixed schedule, split control, both
page policies, all 64 workers and every previous gate.

A worker region spans 2,051 pages on this build under the
[thread layout assumptions](../live_buffer/body_size/workers/maps/).
The idle preflight on the guarded build found all 64 poll frames
spaced 2,051 pages apart inside **one** mapping. It had an extra
512 pages. Test whether growth lies inside worker regions, in the
rest of the same mappings, or in separate anonymous mappings.
Check the full region around each blocked frame against the
existing band. Compare changes at both later quiet cuts. If even
crediting all growth in mappings containing the frames cannot
cover the miss, a worker stack change alone would be insufficient
under this accounting. Do not adjust any measured verdict.

## What the new measurements distinguish

In [reverse concurrent guarded work with huge pages disabled](joint/review/disable/quiet.jsonl)
the middle sample grew from 2,448 to 3,472 KiB. The original
worker bands grew by 136 KiB. Separate anonymous `nh` mappings
whose virtual sizes were multiples of 2 MiB grew by 884 KiB.
The remaining mappings grew by 4 KiB. Even assigning the full
worker increase to something we could remove leaves 644 KiB over
the whole KiB limit. The last cut alone leaves 384 KiB over.

The [first](first-regions.jsonl) and [reverse](review-regions.jsonl)
observations expose a narrower difference. Within each process,
take the highest RSS at any quiet cut of any **single** anonymous
`nh` mapping exactly 2 MiB long outside the worker mappings. The
guarded maxima range from 456 to 476 KiB. Staging keeps them
between 60 and 64 KiB. This is a description of these observations.
There is no new size threshold. Mappings can merge and disappear.
Even a large amount resident at the first cut can hide a later
miss by raising the growth denominator.

Each pair below is guarded / staged. The gap is the largest
remaining quiet miss in KiB after crediting positive net growth
in mappings containing the worker frames at each later cut.
The memory verdict still uses the original quiet and peak checks.
Full active server CPU in ms per upload includes GETs. Driver
runnable wait is the sum across the three active periods in ms.
The last column counts checked replies per active second.

| Order | Schedule | Policy | Largest single KiB | Gap | Quiet miss | Server CPU | Driver wait | Replies/s |
|---|---|---|---:|---:|---|---:|---:|---:|
| First | Joint | Inherit | 456 / 60 | 203 / 0 | Yes / No | 32.62 / 88.02 | 332 / 499 | 171 / 66 |
| First | Joint | Disable | 456 / 60 | 0 / 0 | No / Yes | 64.00 / 52.09 | 670 / 379 | 96 / 118 |
| First | Split | Inherit | 460 / 60 | 1672 / 1816 | Yes / Yes | 50.53 / 46.13 | 781 / 363 | 64 / 103 |
| First | Split | Disable | 476 / 64 | 108 / 0 | Yes / No | 53.50 / 63.59 | 576 / 863 | 79 / 74 |
| Review | Joint | Inherit | 460 / 64 | 212 / 0 | Yes / No | 44.61 / 37.00 | 504 / 435 | 158 / 168 |
| Review | Joint | Disable | 472 / 60 | 644 / 0 | Yes / No | 43.66 / 42.56 | 309 / 236 | 150 / 143 |
| Review | Split | Inherit | 472 / 60 | 0 / 0 | No / No | 47.70 / 67.07 | 323 / 572 | 112 / 75 |
| Review | Split | Disable | 472 / 60 | 0 / 0 | No / Yes | 34.98 / 98.85 | 344 / 1086 | 137 / 49 |

Both inherited split processes in the first order also had a
2,048 KiB anonymous huge page at a failing cut. All 2,304 replies,
384 planned refusals, credit recoveries, observed peaks and stops
passed. The highest sampled peak was 44,372 KiB and the slowest
small GET was 483.25 ms. No cut, reset or traffic error.
With huge pages disabled the staged build used **more** CPU
through the last upload of each split batch in aggregate across
three periods in each order (42.55 vs 36.78 and 72.28 vs 22.74
ms/upload). Both directions differ from [§663](../fixed_phases/).
This host used CPUs 2 and 3 here and 2 through 4 in §663.
Do not infer a reliable speedup or change the shipping listener.

## What to change next

Rattle’s [heap segments](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/size.rt#L6-L23)
can occupy exactly 2 MiB after kernel rounding. The
[allocator](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc.rt#L17-L23)
distinguishes ordinary blocks up to 258,048 bytes from larger
ones. [Releasing kept memory](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc/kept.rt#L82-L90)
can unmap cached blocks and empty segments. A segment with live
blocks may stay mapped. The measurements cannot identify a heap
owner, a live block or whether a particular worker ran cleanup.

The [stage patch](../fixed_stage/stage.patch) changes both the
first large reservation and the final growth near the declared
length. Try just the first reservation next, holding the ordinary
final growth rule fixed. Check the whole peak, since removing
the last reservation can restore excess capacity. Keep the old
split and concurrent failures. Leave #257, #4 and #9 open.

## Measurement contract

The [capture](capture.py) consumes the same single quiet smaps
read and the same band checks as §663. It classifies each anonymous
`nh` mapping once even when it contains several workers. The
[thread layout](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/runtime/src/thread.rt#L372-L418)
places thread locals above the stack. Assume the polling stack
pointer is in the last stack page, with one page of locals above
it and 2,049 pages below it including reserve. Reject overlaps
or a selected interval crossing a mapping boundary. For each
worker, check the original 65-page mask against the larger
present-bit sample. Check the same poll frames again after
reading all workers. No addresses, page numbers or task IDs
are archived. Only totals and masks are retained.

The extra scan took 2.85–66.66 ms outside the active interval.
All selected ranges fit in one 527,104 KiB mapping per sample.
The 32 KiB residual is the difference between earlier smaps RSS
and later present-bit totals. The two are not atomic. The exact
division within a mapping depends on the layout assumptions.
The whole-mapping growth bound is independent of those offsets
when the same mapping contains every selected frame.

[Regions.lean](Regions.lean) proves the remaining integer gap
is positive exactly when every removal up to that net increase
still misses the original 10% rule, keeping the first reading
fixed. [Replay](replay.py) checks all 32 later cuts and retains
the §663 verdict. Breaking the strict boundary fails the proof.
The tests also reject overlap, a partial region, a mismatched
band, an impossible edge count and inconsistent RSS totals.
Moving one page between plausible nonworker sizes without
changing totals can pass. No new concurrency logic was added.
The existing split schedule retains its [bounded TLC scope](../fixed_phases/Phases.tla).

## Reproduce

Use the [§657 build instructions](../fixed_stage/BUILD.md). The
Rattle sources and diagnostic build inputs are unchanged at
f3472cbd. Set `n` to the publication directory. Both agents checked
the same binaries on this host. Codex `root` ran review from a
separate archive of a4eadf0f and verified d7d0ae82 by replay and
22 tests. Both captures and replay returned 1. Together the two
orders had eight misses in 16 starts. The old §663 archive still fails
11/16. The host denied network namespaces, so both agents took
the same exclusive lock without that launcher. Run each command
separately to preserve negative results.

```bash
source env.sh
w=$PWD/bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
p=$m.worker_spans
out=$(mktemp -d)
cc -std=c17 -O2 -Wall -Wextra -Werror "$w/process_pages/launch.c" -o "$out/launch"
cmp "$out/launch" "$n/launch"
(cd "$n" && sha256sum -c "$w/fixed_stage/hashes")
for app in guarded stage hold; do cmp "$n/$app" "$n/$app.verdict"; done
flock ../scratch/wire/timing.lock taskset -c 2,3 python tools/netns.py python -B -m "$p.capture" "$n" "$out"
flock ../scratch/wire/timing.lock taskset -c 2,3 python tools/netns.py python -B -m "$p.capture" "$n" "$out" --reverse
python -B -m "$p.replay" "$out"
python -B -m "$p.replay"
python -B -m unittest "$p.test_regions" "$m.fixed_phases.test_phases"
TLC_JAR=../scratch/tla2tools.jar python -B -m "$m.fixed_phases.model"
```
