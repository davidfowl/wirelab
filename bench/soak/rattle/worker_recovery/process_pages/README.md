# Can the listener avoid the late huge-page jump?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) · [Previous paired starts](../shared_idle/)

## Expected behavior before measurement

Leave the driver and the machine's huge-page policy alone. Start a
new Linux process for each listener. Require an eligible parent,
compare inheriting that eligibility to disabling transparent huge
pages in the child only, and check the setting on the actual listener
after exec. In the latter case expect zero anonymous huge pages at
every quiet sample. Do not use that as a substitute for memory limits.

Use the same native ordinary and guarded shared-stage executables,
all 64 workers, 32 MiB credit and the original fixed, tiny, partial
and mixed inputs. Require exact replies, ordered reuse, no lost grants,
per-client progress, a two-second small GET bound and a clean stop.
Leave the cold 10% growth and startup plus 64 MiB peak limits in force.
No warmup, extra settlement or sustained run.

In [the previous comparison](../shared_idle/#how-much-could-huge-pages-explain),
eliminating the excess anonymous huge pages from later readings alone
could have covered three of four misses. It would have missed another
12 KiB at the **middle** fixed sample. Recheck every later reading
against the actual first one. Keep that counterexample, previous peaks
and failed outcomes. Reject the combined policy on any miss.

## Smaller peaks, four cold misses

**Do not adopt this policy.** The guarded shared-stage candidate with
transparent huge pages disabled passed the peak plan in all eight starts.
Its mixed peaks were 41,572 and 42,156 KiB. All 44 disabled quiet samples
across the two builds had zero anonymous huge pages. The candidate still
missed cold growth on both fixed starts, one paused upload start and
one mixed start. The inherited candidate missed twice in these orders
and [four times previously](../shared_idle/). Keep both observations.

[First](first/) runs inherited eligibility, then disabled. Each
workload starts the ordinary listener followed by the candidate.
Codex `root` ran [review](review/) from a separate archive at
[62431dc2](https://github.com/davidfowl/wirelab/commit/62431dc2b43c9365ca76508c6acd87ce97245803)
on the same host with the same native executables and a separately
built byte-identical launcher. Review reversed both policy and build
order. Each of the four blocks returned 1 with the original failures.
The same reviewer independently reproduced replay at b808b344 with
Lean, ten tests and the launcher controls.

The gap is the minimum whole KiB reduction needed at the worst later
quiet sample with the first reading fixed. Server CPU covers the whole
process per counted successful reply. Client CPU and time runnable
but off CPU cover the driving thread's active periods. GET p99 is the
largest period p99 for small requests. Read each line as one cold start.

### Guarded shared stage

| Work, series, policy | Quiet KiB | Gap KiB | Peak KiB | Replies | Server µs/reply | GET p99 ms | Driver CPU / wait ms |
|---|---|---:|---:|---:|---:|---:|---:|
| fixed first inherit | 2584 → 2676 → 2812 | 0 | 37892 | 144 | 4308.4 | 109.72 | 273 / 429 |
| fixed first disable | 2644 → 2864 → 2944 | 36 | 37440 | 144 | 5915.7 | 113.08 | 311 / 265 |
| fixed review disable | 2640 → 2764 → 2912 | 8 | 33124 | 144 | 7764.6 | 117.98 | 615 / 165 |
| fixed review inherit | 2564 → 2652 → 4860 | 2040 | 39156 | 144 | 14697.7 | 216.95 | 1220 / 507 |
| tiny first inherit | 2288 → 2312 → 2308 | 0 | 7724 | 144 | 612.3 | 21.76 | 78 / 21 |
| tiny first disable | 2288 → 2240 → 2352 | 0 | 3848 | 144 | 1382.1 | 18.81 | 72 / 11 |
| tiny review disable | 2380 → 2336 → 2344 | 0 | 3752 | 144 | 3639.3 | 49.02 | 187 / 32 |
| tiny review inherit | 2308 → 2356 → 2448 | 0 | 5860 | 144 | 1282.2 | 20.83 | 68 / 9 |
| partial first inherit | 2540 → 2616 → 2624 | 0 | 35240 | 144 | 6923.4 | 20.79 | 297 / 132 |
| partial first disable | 2340 → 2592 → 2488 | 18 | 33136 | 144 | 8494.1 | 35.32 | 355 / 80 |
| partial review disable | 2444 → 2504 → 2476 | 0 | 33672 | 144 | 5069.0 | 24.39 | 165 / 81 |
| partial review inherit | 2400 → 2292 → 2640 | 0 | 37100 | 144 | 8573.3 | 14.37 | 287 / 86 |
| mixed first inherit | 6380 → 6232 | 0 | 48028 | 18021 | 770.4 | 55.76 | 5442 / 4373 |
| mixed first disable | 4480 → 4556 | 0 | 41572 | 21603 | 801.8 | 58.32 | 6589 / 3183 |
| mixed review disable | 4020 → 4472 | 50 | 42156 | 21975 | 769.0 | 94.28 | 6500 / 3304 |
| mixed review inherit | 4468 → 12452 | 7538 | 56792 | 18555 | 943.4 | 74.71 | 5902 / 3932 |

The reverse partial start with inherited eligibility reached exactly
110% of its first quiet reading and passed. In the first disabled
partial start the final reading would also pass, yet the middle one
missed by 18 KiB. The [tests](test_pages.py) retain this example and
the previous fixed-upload counterexample with 12 KiB still needed
after a hypothetical huge-page saving. No bytes are deducted from
any verdict.

### Ordinary listener

| Work, series, policy | Quiet KiB | Gap KiB | Peak KiB | Replies | Server µs/reply | GET p99 ms | Driver CPU / wait ms |
|---|---|---:|---:|---:|---:|---:|---:|
| fixed first inherit | 23988 → 39768 → 58748 | 32362 | 58748 | 144 | 4228.2 | 148.98 | 522 / 294 |
| fixed first disable | 37792 → 51756 → 60712 | 19141 | 60712 | 144 | 5566.5 | 92.8 | 324 / 296 |
| fixed review disable | 29980 → 42156 → 52924 | 19946 | 52924 | 144 | 11166.6 | 111.93 | 579 / 265 |
| fixed review inherit | 31984 → 37632 → 48828 | 13646 | 48828 | 144 | 8339.1 | 128.08 | 451 / 281 |
| tiny first inherit | 3648 → 4116 → 4168 | 156 | 4168 | 144 | 614.2 | 28.15 | 90 / 28 |
| tiny first disable | 3656 → 3784 → 3848 | 0 | 3848 | 144 | 1154.0 | 26.32 | 74 / 23 |
| tiny review disable | 3700 → 3800 → 3892 | 0 | 3892 | 144 | 1108.0 | 36.23 | 46 / 15 |
| tiny review inherit | 3652 → 3996 → 4164 | 147 | 4164 | 144 | 1479.7 | 28.68 | 108 / 21 |
| partial first inherit | 31884 → 38784 → 42044 | 6972 | 42044 | 144 | 5084.1 | 19.96 | 317 / 83 |
| partial first disable | 37368 → 41992 → 44428 | 3324 | 44428 | 144 | 7742.4 | 29.77 | 415 / 91 |
| partial review disable | 32324 → 50964 → 60220 | 24664 | 60220 | 144 | 8836.5 | 47.94 | 474 / 73 |
| partial review inherit | 31556 → 35688 → 45196 | 10485 | 45196 | 144 | 5940.9 | 14.44 | 243 / 62 |
| mixed first inherit | 74380 → 98544 | 16726 | 98544 | 14818 | 1092.5 | 117.76 | 6374 / 3325 |
| mixed first disable | 81504 → 89544 | 0 | 89544 | 19080 | 820.9 | 74.11 | 6594 / 3245 |
| mixed review disable | 75924 → 93068 | 9552 | 93068 | 19258 | 854.9 | 96.37 | 6330 / 3492 |
| mixed review inherit | 89136 → 98356 | 307 | 98356 | 16535 | 1024.2 | 77.81 | 6082 / 3963 |

All four ordinary mixed peaks exceeded startup plus 64 MiB even when
the quiet ratio passed. The candidate used less CPU per reply than
ordinary in all four mixed pairs. On the candidate, disabling huge pages
cost more CPU on both tiny starts and increased mixed GET p99 both
times. Mixed reply counts differ with progress. The client waited
3.2–4.4 seconds runnable per mixed start. These short shared-host
comparisons cannot establish a speedup or predict deployment results.

Across 32 fresh listeners there were 153,301 successful counted replies,
1,174 refusals, 480 cuts, 11,376 resets and zero response errors.
Each steady client completed at least 262 requests per mixed period.
The longest small GET was 500.46 ms. All 88 periods restored 32 MiB
credit. The largest active sampling gap was 265.3 ms, so a short peak
could escape. [The workload and checks](../shared_idle/#what-the-checks-cover)
retain fixed and chunked decoding, successors on reused connections,
per-client progress and the independent active and driver peak checks.
The raw samples retain the individual startup and ceiling values.

## What still grew?

The quiet VmRSS equaled summed smaps RSS at all 88 readings. They
are sequential observations. The `nh` and `hg` columns below group
unnamed mappings by no-huge-page and huge-page advice. Neither flag
identifies an allocation or says how it is backed. Every row below
had **zero** reported anonymous huge pages. Each delta compares the
first sample with the worst later one on the disabled candidate.

| Miss | New reader tasks | Δ nh KiB | Δ hg KiB | Cold gap KiB |
|---|---:|---:|---:|---:|
| [First fixed](first/disable/quiet.jsonl) | 3 | 300 | 0 | 36 |
| First partial | 1 | 252 | 0 | 18 |
| [Review fixed](review/disable/quiet.jsonl) | 10 | 272 | 0 | 8 |
| Review mixed | 0 | −16 | 468 | 50 |

In review mixed, 58 non-main tasks had positive cumulative Linux
`rchar` at both readings. The growth persisted with **no new readers**.
The [pinned heap](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/local.rt#L280-L305)
can still request whole segments. Ordinary pages in a region with
huge-page advice can become resident as that region is used. These
totals cannot separate a live object from a kept page, attribute it
to a worker or measure total bytes allocated. In particular the
`hg` increase does not prove a missed cleanup.

## Could the 500 ms timer have fired?

[Byte accounting](quiet.py) subtracts one successful readiness query
per process and the prescribed active and settlement requests from
non-main task reads. The latter requests occupy 33,557,185 bytes for
fixed, 2,775 for tiny and 33,557,553 for partial. Each of 72 such
periods left 350 bytes, exactly seven 50-byte `/free` polls. Assume
every planned request is consumed once, `rchar` accounts for each
incoming byte once, task identities are stable and the wire format
matches the plan. Exclude any other worker reads, including reads
of a matching size. No mixed polling cadence follows from this
calculation. Variable mixed inputs are excluded.

[Lean](Quiet.lean) recovers the count under those assumptions.
[run.quiet](../../../run.py#L259-L268) sleeps 300 ms after every
completed poll. With each sleep lasting at least 300 ms and all
other intervals nonnegative, the earliest reply therefore preceded
settlement by at least 2,100 ms. Only the final poll reply could
have been within the last 500 ms. The settlement request itself
arrives afterward. [Replay](replay.py) checks all 72 inputs against
Lean and all 56 later RSS comparisons against [Gap](../shared_idle/Gap.lean).
One extra byte breaks the count. Another 50 could pass as an eighth
poll, and consistently permuting task positions still passes.

A long quiet interval gives a worker time to release pages. A poll,
a stale event or an interrupt can restart a wait. A worker may also
skip the release when it is the last counted waiter. The earlier
[one- and two-worker traces](../shared_idle/waits.jsonl) cannot show
whether any of the 64 workers timed out in these runs.
We reran Stage, Guard and
Idle in Lean and both [worker and credit models](../shared_idle/#what-the-checks-cover)
with TLC, retaining all seven expected counterexamples. Their
assumptions are unchanged. Neither model supplies per-worker clocks.
Before shortening the timer, measure expiry, guard outcome and actual
release for the same workers across a burst and its recovery.

## Reproduce

Linux x86-64, kernel 6.18.64, huge-page policy `madvise`, 2 MiB PMD,
GCC 14.2, Lean 4.19.0. Reuse the [native builds](../shared_idle/#reproduction)
from 2391602a with Rattle 3237c149. The Rattle source tree at 5dd2285d
is identical. The [launcher](launch.c) requires eligibility at entry,
can set [PR_SET_THP_DISABLE](https://man7.org/linux/man-pages/man2/PR_SET_THP_DISABLE.2const.html)
in the child, checks it, then uses execv. [Capture](capture.py) still
compares each native executable with its compiler verdict. It checks
the running image, listener and client eligibility at startup and
every quiet reading. The [launcher controls](control.py) omit the
setting and then also change the readback. The latter exits zero but
post-exec observation catches it.

Run the finite comparisons serially with the shared timing lock.
On this host network namespaces were denied and the runs used
exclusive ephemeral loopback on CPUs 2–4. The following assumes
`ordinary` and `both` name the two native executable paths.

```bash
source env.sh
m=bench.soak.rattle.worker_recovery.process_pages
d=bench/soak/rattle/worker_recovery/process_pages
out=$(mktemp -d)
cc -std=c17 -Wall -Wextra -Werror -O2 "$d/launch.c" -o "$out/launch"
mkdir -p ../scratch/wire
run_pages() {
    flock ../scratch/wire/timing.lock taskset -c 2-4 python tools/netns.py \
        python -B -u -m "$m.capture" "$ordinary" "$both" "$out/launch" "$@"
}
run_pages "$out/first"
run_pages "$out/review" --reverse
python -B -m "$m.replay" "$out"
```

Offline archive checks preserve failed outcomes. The launcher control
needs a Linux host with an eligible parent and executable temporary
directory. No listener is started by the following commands.

```bash
source env.sh
m=bench.soak.rattle.worker_recovery.process_pages
python -B -m "$m.control"
python -B -m unittest "$m.test_pages"
python -B -m "$m.replay"
```
