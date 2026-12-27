# Do the mixed deadline misses recur on a quieter host?

Use the [same two native builds](../return_credit/) and the original
mixed protocol for #257. Keep both rejected observations. Check
every response, per-client progress, 32 MiB credit return, clean
shutdown, two-second small GET limit, 10% quiet growth and startup
plus 64 MiB peak. Test two guarded passes then one, each against an
ordinary cold listener in that order. No warmup or system changes.

## New reservation to test

Try an earlier first shared allocation on a separate native build.
Use the [guarded stage](../shared_idle/) without counters, with its
existing single cleanup policy. Keep the staged vector worker-local
through 16 KiB instead of 32 KiB for grants above the pinned small
block limit. Then use up to 256 KiB, then the original 524,192 bytes,
then the charged size. No new timer or synchronization.

The goal is to reduce local allocations across workers, while keeping
the same first 512 KiB mapping and final remap on fresh listeners.
Keep the original accepted-length bounds, exact charge, ordered
successor replies, recovery, peak and progress checks. The existing
direct read still needs room for the whole offer. No additional
allocation for a read returning zero. Short fixed grants and one-byte
chunked bodies should remain unaffected.

## What happened to the two rejected comparisons?

**Neither deadline failure recurred.** Keep the
[incomplete read and both late slow requests](../return_credit/#two-rejected-reverse-blocks).
Even the response-clean repeat **failed all four starts** on memory.
Comparing [two passes](reverse/two/work/samples.csv) then
[one](reverse/one/work/samples.csv), each followed by an ordinary
listener, produced 85,111 checked successes, 5,933 resets, 239 cuts,
291 refusals and no response errors. The slowest small GET took
643.69 ms. Every steady client completed at least 350 requests per
period. The longest active sample gap was 367 ms rounded up.

The tables give every quiet RSS reading and the maximum over **all**
later samples of the KiB needed to meet first quiet RSS plus 10%.
Remaining is the [same maximum](../shared_idle/Gap.lean) after
subtracting, from each shortfall separately, up to the increase
in reported anonymous huge pages. This is hypothetical and changes
no verdict. Peak takes the maximum of the original measurements and
the concurrent sampler. Server CPU covers process lifetime per
checked success. GET p99 is the largest small-GET period p99. Driver
CPU and time runnable off CPU cover the active client thread.

| Build | Quiet KiB | Gap | Remaining | Peak / limit KiB | Replies | Server µs/reply | GET p99 ms | Driver CPU / wait ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| two | 8240 → 6144 | 0 | 0 | 75700 / 67252 | 23289 | 741.3 | 126.42 | 6171 / 3537 |
| ordinary | 80568 → 86588 | 0 | 0 | 86588 / 67216 | 27193 | 634.9 | 57.89 | 6629 / 3295 |
| one | 4604 → 8472 | 3408 | 0 | 51552 / 67256 | 16311 | 985.3 | 101.45 | 6311 / 3466 |
| ordinary | 81008 → 97568 | 8460 | 8460 | 97568 / 67216 | 18318 | 924.4 | 68.34 | 6373 / 3414 |

At the start the Linux one-minute load average was 0.15. Other builds
paused and the trials held the shared timing lock. This doesn't
guarantee isolation or establish what caused earlier misses. The
driver still spent over three seconds waiting runnable per start.
The [one](reverse/one.jsonl) and [two](reverse/two.jsonl) snapshots
showed respectively 341 and 437 completed first returns with zero
denials. The second pass completed 174 times. Those calls do not
identify which pages, if any, were unmapped. Codex `root` independently
replayed the 256 worker rows and all four memory misses from
[8a96e24e](https://github.com/davidfowl/wirelab/commit/8a96e24e1323717a9f47be3239272e3dea60c411).

## Can a shorter local stage avoid retaining pages?

Keep RFC 9112 §§6.3, 7.1 and 9.3 body lengths, decoding and
persistent reply order. Apply [early.patch](early.patch) to the
[combined build](../shared_idle/), called `both`. Both variants in
this new comparison have **one** guarded idle return and no counters.
Only the large grant's accepted-slice target in `request_body::append`
changes. Credit is still the fixed size or chunked decoded limit.
Parking can leave the vector live and charged. A handler may keep
the owned request, so we cannot assume this storage can be recaptured
at handoff or when credit returns. The read and copy paths, final
length, 8 KiB input buffer and charge through response remain intact.

For a grant exceeding 258,048, accepting byte 16,385 can request up
to 262,144 slots, avoiding another local doubling. Accepting byte
262,145 can request up to 524,192. Accepting byte 524,193 still
requests the whole grant. Cap every stage by the charge. This spends
more on paused 17–32 KiB prefixes and adds a possible second reservation
for longer bodies. In the [pinned heap](../shared_stage/#why-this-split)
a fresh 512 KiB unit has room for both shared stages, **assuming**
at most 96 bytes of overhead and no allocator decision to move it.
An allocator can keep or move an existing block. No second pool or
timer is added. Small fixed grants still use the original geometric
rule, and GETs bypass upload collection. This tests only Rattle's
native heap and owned collector. Blood and C# have neither this
allocator nor this patch.

[Early.lean](Early.lean) checks both growth and already-reserved
paths over nondecreasing accepted lengths through a fixed charge.
Assume one writer, successful exact reservation with minimum eight
slots and no overflow. The new target stays within max(8, charge)
and max(8, 16 × accepted) at 4 MiB, or max(8, 33 × accepted) at the
library's 16 MiB limit. Jumping straight to 524,192 at 16,385 would
break the 16× bound. In a disposable proof copy replacing the first
`then 262144` with `then 524192` failed both the history induction and
the 16,385-byte example. The whole direct offer must fit, so even a
short read or park cannot force growth. The proof excludes direct
crossings of all three boundaries for large grants. This arithmetic
does not prove the allocator behavior or machine code.

The [read and mapping probe](probe.py) extends the original
[shared-stage checks](../shared_stage/#which-claims-can-we-check)
to 15 lengths per framing. Each fresh one-worker listener handles
one series of fixed, single chunk or 4 KiB chunk uploads. Check length,
checksum, pipelined successor credit and stop. Project positive TCP
reads through [Visit](../visit/Visit.lean), then reject non-8 KiB
offers crossing thresholds. Require one 512 KiB map in the first
crossing interval and one remap to 4,608 KiB in the final one.
[Controls](test_repeat.py) exchange the required first map offsets
and cross an offer by one byte. An 8 KiB offer can still look buffered.
The syscall sequence cannot rule out a copy into a cached block,
prove mapping ownership or measure cumulative allocation.

[TLC](../idle_return/model/) explored 89 distinct states for two
workers, one arrival, skips and weakly fair service and stop. Both
unguarded exhaustion and guarded deferral remain counterexamples.
[Guard.lean](../keep_one/Guard.lean) covers atomic cleanup claims
without competing dispatch or stop. The separate [parked credit
model](../room/eight/refund/parked/model/) covered 27 states per
completion order with two parked uploads and one refusal, finite
visits, eventual tails and weak fairness. All five injected credit
faults still fail. Neither model proves concurrent composition or
timing. Each binary faces the [same grant checks](../parked_collect/check.py)
with one and four workers, both completion orders and Lean replay.

## Did the binary actually enter shared storage earlier?

The [prior](both.jsonl) and [new](early.jsonl) listeners each passed
45 pairs covering 20,282,816 wire bytes and each grant schedule at one
and four workers ([prior](both-credit.jsonl), [new](early-credit.jsonl)). All six
traces fit one 512 KiB map and one remap to 4,608 KiB. The table gives
cumulative TCP bytes read at each call. The chunked map can appear
several pairs earlier because every chunked request is charged 4 MiB.

| Framing | 32 KiB first map | 16 KiB first map | Final remap, both | Non-8 KiB offers, 32 / 16 |
|---|---:|---:|---:|---:|
| Fixed | 471720 | 455336 | 3086287 | 117 / 128 |
| Single chunk | 107115 | 41372 | 2562245 | 113 / 124 |
| 4 KiB chunks | 107298 | 41438 | 2567172 | 0 / 0 |

The old fixed and single-chunk traces include direct offers crossing
262,144 bytes. For example the old fixed 262,145-byte request offered
41,016 bytes at offset 221,129. That crosses by one and fails the new
rule. An unchanged final remap alone would miss the difference.

## Does the earlier reservation improve cold recovery?

Compare [forward](first/work/samples.csv) and
[reverse](review/work/samples.csv) under the exact [four cold
workloads](../shared_idle/#what-the-checks-cover). The second run is
Codex `root` from a separate archive of 8a96e24e on the same host with
the same two executables. Each fixed, tiny and partial start has three
periods with eight grants, eight refusals and twenty independent
clients. Partial holds all credit with one byte on each socket during
two rounds of echoes, then verifies the replies, successors and full
refund. Mixed runs two five-second periods. No extra warmup, worker
activation or settlement. The byte-count [poll check](../process_pages/quiet.py)
assumes one consumption of every planned request and no extra reads
of matching size. It excludes mixed traffic, cannot identify the
worker running cleanup and does not prove a timer fired.

| Series, workload, build | Quiet KiB | Gap | Remaining | Peak / limit KiB | Replies | Server µs/reply | GET p99 ms | Driver CPU / wait ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| first fixed both | 2616 → 2924 → 2996 | 119 | 119 | 33520 / 67212 | 144 | 10366.6 | 484.21 | 1066 / 523 |
| first fixed early | 2620 → 2656 → 2928 | 46 | 46 | 39376 / 67220 | 144 | 6445.1 | 135.18 | 514 / 351 |
| first tiny both | 2200 → 2252 → 2284 | 0 | 0 | 5656 / 67212 | 144 | 1683.7 | 36.38 | 73 / 42 |
| first tiny early | 2324 → 2252 → 2252 | 0 | 0 | 7668 / 67220 | 144 | 1145.4 | 49.26 | 156 / 73 |
| first partial both | 2388 → 2524 → 2648 | 22 | 22 | 35568 / 67220 | 144 | 8171.4 | 25.25 | 407 / 205 |
| first partial early | 2296 → 2612 → 2504 | 87 | 87 | 39044 / 67220 | 144 | 5842.4 | 21.24 | 350 / 110 |
| first mixed both | 6872 → 10876 | 3317 | 0 | 60704 / 67220 | 8841 | 1584.6 | 166.49 | 4360 / 5383 |
| first mixed early | 5056 → 6644 | 1083 | 0 | 48548 / 67224 | 12633 | 1129.4 | 108.01 | 5699 / 4139 |
| review fixed early | 2640 → 2868 → 2788 | 0 | 0 | 38920 / 67224 | 144 | 8847.5 | 168.4 | 636 / 249 |
| review fixed both | 2680 → 2748 → 2752 | 0 | 0 | 37044 / 67224 | 144 | 10186.7 | 167.14 | 488 / 354 |
| review tiny early | 2300 → 2408 → 2460 | 0 | 0 | 7884 / 67224 | 144 | 3887.0 | 28.33 | 73 / 29 |
| review tiny both | 2296 → 2396 → 2368 | 0 | 0 | 5460 / 67224 | 144 | 7156.6 | 682.51 | 927 / 539 |
| review partial early | 2524 → 2360 → 2380 | 0 | 0 | 36772 / 67224 | 144 | 5881.2 | 23.57 | 286 / 89 |
| review partial both | 2380 → 2388 → 2288 | 0 | 0 | 36992 / 67080 | 144 | 5606.1 | 25.2 | 198 / 113 |
| review mixed early | 4444 → 6772 | 1884 | 0 | 43436 / 67224 | 7344 | 2047.3 | 187.03 | 5049 / 4995 |
| review mixed both | 4832 → 8248 | 2933 | 0 | 54196 / 67208 | 19219 | 778.5 | 118.02 | 5870 / 4036 |

**Reject the earlier reservation for now.** Each binary missed
four of eight starts on cold growth. Both passed all sampled peaks.
Each missed fixed and paused uploads in the first order and mixed
traffic in both orders. In particular the new first partial start
needed an 87 KiB saving at its middle sample. The last sample
alone would pass. The [test](test_repeat.py) rejects erasing that
miss. Anonymous huge pages were zero in each fixed and paused
reading. The first partial candidate's unnamed `nh` RSS rose 316 KiB
as cumulative readers increased from 37 to 47. It then fell 108 KiB
even though another five workers first read. This grouping includes
stacks and heaps, and these observations cannot identify ownership.

All four mixed misses fit within the incremental anonymous huge pages.
The candidate's mixed peaks were lower in both orders. But it did less
work in reverse, serving 7,344 replies against 19,219. Server CPU per
reply, GET p99 and client runnable wait all reversed direction.
Even tiny, which bypasses both new thresholds, showed a 682.51 ms
outlier on the prior build. Across 44 periods the two arms served
49,765 checked replies, 532 refusals, 238 cuts and 4,435 resets with
zero response errors. Each mixed steady client completed at least 120
requests each period. All quiet readings recovered 32 MiB credit with
two sockets and 66 threads. Lean inferred six to seven polls in all
36 fixed-count periods. Both orders exited 1. Up to 593 ms separated
active samples. A transient peak could escape. Replay cannot recover
raw bytes, unrounded latency or independent exit status.

Do not infer a speedup or attribute these shared-host timings to one
parameter. Next separate stack and thread heap pages touched by first
use from changes in an existing worker, with constant reader coverage
as a control. The reverse fixed candidate gained 228 KiB in `nh` at
its middle reading with 38 readers throughout. Counting new readers
alone cannot explain that increase. Keep the [older cold GET misses](../cold_get/)
and [process-only huge-page controls](../process_pages/). The mixed
improvement does not resolve #257.

### What changed at constant reader coverage?

The [ordinary cold GET](../cold_get/) prediction of 2,052 KiB
additional `nh` virtual space per new reader fails in **all 28**
comparisons to the first quiet reading in these two guarded builds.
However, subtracting 4 KiB per new reader leaves a whole multiple of
2,048 KiB every time. For the first partial candidate, virtual size
rose 8,232 KiB at ten new readers. By the final reading, fifteen new
readers corresponded to just 60 KiB of net growth. In reverse fixed,
with 38 readers throughout, virtual size rose 4,096 KiB then fell
8,192 KiB. Counts include probes. Mixed reads are not reconciled.

This retrospective pattern fits page-rounded [local heaps](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/local.rt#L82-L92)
and changing [segment counts](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/size.rt#L7-L17).
It cannot distinguish a segment leaving from any other whole-unit
change. The archive test catches a 4 KiB shift but allows a 2,048 KiB
shift under that check. It does not impose a new gate on fresh runs.

## Reproduce on Linux x86-64

All four native executables share the Rattle source tree
`da4732ba31fa066cde30adc8c03626357a8a0e5d` and pinned Rattle
3237c149. Reuse [ordinary and diagnostic](../return_credit/#reproduce)
and [both](../shared_idle/#reproduction). For early we checked the
recorded Bazel graph with `evidence/check-rattle-plan.py`, checked
the changed library sources and adapter reached the relevant actions,
then ran fresh library Interface through Typing and soak Bodies through
Publish. This trusts the graph and cached component outputs. Each
executable matched its compiler verdict byte for byte. Archive replay
pins the digests. Fresh stage comparisons require identical hashes
across both orders, mapping and held-credit checks.

To rebuild normally from the repository root with tools beside the
checkout, set `ordinary` and `diagnostic` from the prior build above.
Run each series exclusively and keep failures. Here the host denied
namespaces, so we omitted `python tools/netns.py` and used coordinated
ephemeral loopback. The original mapping and credit probes for `both`
used CPU 3 alone. Timed comparisons used CPUs 2–4.

```bash
source env.sh
w=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
n=$m.quiet_repeat
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
mkdir -p ../scratch/wire
run_trial() {
    flock ../scratch/wire/timing.lock taskset -c 2-4 python tools/netns.py python -B -u -m "$@"
}
run_trial "$n.capture" "$ordinary" "$diagnostic" "$out/reverse" --reverse
python -B -m "$n.replay" "$out/reverse"
for arm in both early; do
    mkdir "$out/$arm"
    git archive 6027e479 src/rattle | tar -xC "$out/$arm"
    for p in parked_collect/charged shared_stage/shared idle_return/idle keep_one/guard; do
        git -C "$out/$arm" apply "$PWD/$w/$p.patch"
    done
    if [ "$arm" = early ]; then
        git -C "$out/$arm" apply "$PWD/$w/quiet_repeat/early.patch"
    fi
    (cd "$out/$arm/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    exe="$out/$arm/src/rattle/bazel-bin/soak"
    cmp "$exe" "$exe.verdict"
    run_trial "$n.probe" "$exe" >"$out/$arm.jsonl"
    run_trial "$m.room.eight.refund.parked.capture" Rattle "$exe" >"$out/$arm-credit.jsonl"
done
both="$out/both/src/rattle/bazel-bin/soak"
early="$out/early/src/rattle/bazel-bin/soak"
run_trial "$n.stages" "$both" "$early" "$out/first"
run_trial "$n.stages" "$both" "$early" "$out/review" --reverse
python -B -m "$n.check" "$out"
```

Archive checks with Lean 4.19.0 and the pinned TLC jar follow.
Both replay commands exit 1 on the archived misses.

```bash
source env.sh
w=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
lean -DwarningAsError=true "$w/quiet_repeat/Early.lean"
lean -DwarningAsError=true "$w/shared_stage/Stage.lean"
lean -DwarningAsError=true "$w/keep_one/Guard.lean"
python -B -m "$m.idle_return.model.check"
python -B -m "$m.room.eight.refund.parked.model.check"
python -B -m unittest "$m.quiet_repeat.test_repeat"
python -B -m "$m.quiet_repeat.replay"
python -B -m "$m.quiet_repeat.check"
```
