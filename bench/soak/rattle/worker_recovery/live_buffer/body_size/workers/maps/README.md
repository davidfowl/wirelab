# Where does quiet memory grow?

[#257](https://github.com/davidfowl/wirelab/issues/257) · [Worker coverage](../)

Keep the local cold-start rule. The higher of the second and third
quiet RSS readings must stay within 10% of the first. Keep the original
peak, deadline, credit and progress checks. Preserve the fixed number
of GETs, uploads, probes and successors for each wave and the same
worker counters. Do not reset the baseline or force extra release.

First vary the worker count on an idle listener. Look for a group of
anonymous mappings whose virtual size grows with the number of
threads. If this group can be separated, compare its resident growth
with that of other mappings at the three regular quiet samples. If
groups overlap, keep the ambiguity. Mapping sizes alone do not assign
pages to a particular worker or allocation.

## Predictions for an independent repeat

The initial idle ladder gave 547,616 KiB of unnamed `nh` mappings at
64 workers. In the first 4 KiB control that grew to 656,372 KiB then
678,944 KiB. Test this prediction on every quiet sample in a repeat
with the same executable, page size and stack limit.

* Add **2,052 KiB of virtual space** per worker with a recorded head
  to the 64-worker idle value. This would fit one 4 KiB local heap
  and one page-rounded 2 MiB segment. The stacks already exist at idle.
* Expect net resident growth between quiet samples in `nh`, including
  after its virtual size has stopped rising. Check changes in the other
  groups separately. Keep any disagreement with the existing VmRSS.
* For 4 MiB uploads, with release skipped or done while bodies are
  held, expect 8 × 4,608 KiB of extra virtual space without either
  huge-page flag, compared to the 4 KiB starts. Check whether it goes
  away with release after the replies.

These are predictions for this diagnostic. Do not use them as limits,
as proof of ownership or to subtract memory from the original verdict.

## What repeated

Both native captures exited **1**. All 12 small starts and the four
large starts with release after the replies missed cold growth by the
second reading. All 7,776 counted replies passed. Every quiet sample
had 32 MiB free, 67 threads and two sockets. No sampled peak crossed
startup plus 64 MiB. The longest gap between active samples was
119.8 ms, so a brief peak could escape.

The [predictions](https://github.com/davidfowl/wirelab/commit/0ffc0801)
held at all 36 [repeat](review/maps.csv) readings, including the first
small control with 45 workers seen instead of the [original](records/maps.csv)
53. Virtual size in the unnamed `nh` group was 639,956 instead of
656,372 KiB. Every process reached 678,944 KiB at 64 workers by
reading two. **Resident memory then rose again at that same virtual
size.** All net growth in both intervals matched the increase in this
group. Its RSS equaled its private dirty and anonymous totals, three
overlapping measures of the same size. No swap or anonymous huge
pages were reported for this group.

| Body | Starts | RSS rise 1→2 KiB | Rise 2→3 KiB | Max sampled KiB | Active server CPU µs per counted reply | Max GET dispatch ms | Max period GET p99 ms | Max client runnable wait ms per period |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 KiB | 12 | 664–1,088 | 56–100 | 5,264 | 145.6–434.0 | 12.29 | 14.50 | 9.84 |
| 4 MiB | 12 | 544–700 | 20–24 | 37,844 | 2,742.2–8,042.6 | 8.11 | 9.24 | 55.09 |

As in the [parent](../#work-and-cost), count 108 replies per period.
Dispatch ends at coroutine entry. GET latency runs from entry to
validated reply. The p99 is the maximum of 60. CPU includes probes.
The workloads had 136 and 241 prefix polls respectively. These short
trials cannot establish a speedup or steady-state recovery.

The eight large starts which passed retained **32,800 KiB more RSS**
in the unnamed group without advice at all three readings. Its size
was 299,132 KiB vs 262,268 for both small bodies and large uploads
with release after recovery. Its RSS was 32,876 vs 76 KiB.
Releasing after the replies reduced memory use and made comparable
later increases exceed 10% of a much smaller first reading. Keep the
absolute and relative checks. Admission credit alone misses this cost.

## What Linux can distinguish

[Idle](records/idle.csv) and [repeat](review/idle.csv) listeners
received no requests. At 1, 8, 32 and 64 configured workers, in both
directions, unnamed `nh` virtual size was 22,560 + 8,204 KiB per
configured worker. Resident totals were 204, 264, 468 and 744 KiB.
The [adapter](../../../../../../../../src/rattle/checks/soak.rs#L57-L60)
spawns the serving thread. The [listener](../../../../../../../../src/rattle/src/shutdown.rs#L330-L337)
starts the configured number plus one. The main thread has a separate
Linux stack. Reviewer native_build checked these paths and the pinned
Rattle runtime against the [executable](../sha256).

* [Thread regions](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/runtime/src/thread.rt#L6-L8)
  include a reserve, stack and thread locals. In this build the
  8,192 KiB stack plus 4,112 bytes of reserve, 4,096 bytes of thread
  locals and 16 for entry round to 8,204 KiB on 4 KiB pages.
* A fresh [local heap](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/local.rt#L82-L95)
  requests 2,104 bytes here. An early [segment](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/size.rt#L6-L23)
  can request 2 MiB less 16 bytes. The [runtime](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/runtime/src/pages.rt#L48-L95)
  asks to avoid huge pages for both sizes. A separate 4 MiB allocation
  plus [metadata and rounding](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc.rt#L227-L306)
  can take 4,608 KiB without advice. Reuse, alignment and advice
  failures can change the result.
* [Lean](Footprint.lean) proves that if the only additions are
  4 KiB locals and 2,048 KiB segments with at most 65 locals, a
  zero residual uniquely determines both counts from workers seen.
  [Replay](replay.py) runs the signed calculation on all samples.
  A single unrelated page can stand in for a local. The assumptions
  cannot be inferred from an exact fit. The existing [worker](../model/)
  and [credit](../../../model/) TLC checks concern assignment and
  ordering. Neither models Linux residency.

The observer adds no requests. It groups the child's Linux `smaps`
immediately after each quiet VmRSS. It saves only group totals for
unnamed mappings with `nh`, `hg` or neither, the main stack and other
named mappings. Flags reflect advice. Mappings can merge. The reads
are separate and the scans took up to 15.53 ms. All sums happened to
agree with VmRSS. Replay preserves any difference, checks the counter
reply preceded the scan and, where another period follows, checks the
scan ended before the next recorded upload connection.

Reviewer independent_wave showed that an impossible 8 KiB resident
in a 4 KiB region could hide inside a plausible total. A [control](test_maps.py)
now rejects it before aggregation and the revised observer passed
another idle ladder. Both traffic archives predate that check. Only
their group totals can be rechecked. Changing timestamps, quiet values
or period numbers breaks replay. A consistent relabelling or offsetting
changes inside a group could still pass. To separate stack and heap
growth, count resident pages by allocation class in a diagnostic build
before changing worker policy. Keep the ordinary mixed failures open.

## Reproduce

Use the [parent build and checks](../#reproduce) with Python 3.12,
Lean 4.19 and the same native binary built from 1779b95c plus the
four diagnostic patches. Reviewer independent_wave ran 0ffc0801 in a
separate checkout on the same host with the same binary. Replay both
archives offline from the root.

```sh
source env.sh
p=bench.soak.rattle.worker_recovery.live_buffer.body_size.workers.maps
d=bench/soak/rattle/worker_recovery/live_buffer/body_size/workers/maps
python -B -m unittest "$p.test_maps"
for series in records review; do
    python -B -m "$p.replay" "$d/$series"
done
```

For a fresh short run with the recorded executable and verdict, set
`binary` as in the parent instructions. This host denied namespaces.
We used exclusive ephemeral ports serially.

```sh
out=$(mktemp -d)
python -B tools/netns.py python -B -m "$p.idle" "$binary" >"$out/idle.csv"
status=0
python -B tools/netns.py python -B -m "$p.capture" "$out/run" "$binary" || status=$?
echo "$status" >"$out/status"
cp "$out/idle.csv" "$out/run/"
python -B -m "$p.replay" "$out/run"
```
