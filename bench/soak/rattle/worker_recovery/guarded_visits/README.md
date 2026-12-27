# Will a 4 KiB reader reduce the guarded listener's footprint?

For [#257](https://github.com/davidfowl/wirelab/issues/257)
keep the prior [guarded 32 KiB collector](../shared_idle/),
64 workers and the same one-shot idle cleanup. Change only the
capacity requested for a bare connection. Keep a reader with
buffered bytes intact over handoff. RFC 9112 §§2.2, 6.3, 7.1
and 9.3 require correct parsing, body boundaries and ordered
successors under additional refills. Preserve charge through
completion and require progress even with all 32 MiB held.

Test a disposable native 4 KiB reader against the existing
8 KiB guarded listener. Check each line and upload boundary,
then compare fixed, one-byte, paused and mixed cold starts in
both orders. Keep the unchanged first quiet RSS plus 10%,
startup plus 64 MiB peak, two-second limit, response and
per-client progress checks. Reject promotion on any miss.

## Why change the reader?

The [last paired starts](../quiet_repeat/) left fixed and paused
shortfalls of 22–119 KiB even with no additional anonymous huge pages.
The [older reader trial](../visit/) cut median quiet RSS with one-byte
uploads, but every mixed and paused start still failed. That trial
predated today's socket handoff and did not have the same collector
or guarded cleanup. Preserve its failures. Test one change against
the identical [combined build](../shared_idle/), including the case
that never fills even a 4 KiB reader.

Each [bare link](../../../../../src/rattle/src/room.rs#L67-L81)
opens a [reader](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/third_party/rust/std/src/io/buf_reader.rt#L43-L63)
with zeroed storage. [bare.patch](bare.patch) replaces that default.
When a [visit parts](../../../../../src/rattle/src/lib.rs#L1025-L1041),
an empty reader gives up its buffer. Otherwise the same reader and
unread bytes return with the socket. This also changes bare visits
outside the graceful listener in this disposable build. Caller-supplied
transport sessions have separate constructors. Blood and C# do not
use this heap or link representation.

[Reader.lean](Reader.lean) models the unread suffix and reader
capacity. Reopening the saved state preserves the unread bytes
followed by the remaining socket stream. Dropping one buffered byte
refutes the corresponding bare-link claim. With 64 active readers the
requested storage falls from 512 to 256 KiB. This cannot bound total
storage. Even one more parked reader breaks the active-only bound.
If every live reader belongs to a distinct admitted socket, the
[512-socket setting](../../../../../src/rattle/checks/soak.rs#L50-L57)
allows up to 2 MiB for the smaller vectors. These are simultaneous
logical capacities assuming successful allocation, faithful transfer,
unchanged socket suffix and no duplicate reader. They exclude
allocator overhead, earlier allocations, resident pages and other
buffers. Neither maximum predicts a quiet reading.

## What must still work?

* On each binary, run the [single-worker visit probe](../visit/probe.py)
  with 52 exchanges, including lines and fields across 4 and 8 KiB,
  fixed bodies, single chunks and chunks up to 4 KiB. Each has a
  pipelined credit successor. Check replies, checksums, EOF and stop.
  [Visit.lean](../visit/Visit.lean) checks every recorded positive
  TCP read against the width and payload intervals. It assumes
  accurate counts, faithful copying and one exchange pair in flight.
  It cannot prove which bytes reached the parser.
* The [direct path](../parked_collect/charged.patch) needs 8 KiB
  already collected and at least that much left. A full offer must
  fit the current vector. [Stage.lean](../shared_stage/Stage.lean)
  also excludes direct crossings of 32,768 and 524,192 for charges
  above 258,048 bytes, assuming successful exact reservation with an
  eight-byte minimum, stable charge and no overflow. [Replay](replay.py)
  checks these boundaries in addition to the original projection.
  An [altered offer](test_reader.py) crossing by one inside a valid
  payload passes the old projection and fails the combined check.
  On the default reader an 8 KiB offer can still look like a refill.
  On the smaller reader that offer is distinct.
* Keep the [grant schedules](../room/eight/refund/parked/) with one
  and four workers, fixed and chunked first, and Lean credit replay.
  TLC retained 27 states per completion order and five faulty
  controls for two parked uploads, one refusal, finite visits,
  eventual tails and weak fairness. [Guard](../keep_one/Guard.lean)
  assumes atomic cleanup reservations without competing dispatch.
  [IdlePool](../idle_return/model/) retained 89 states with skips,
  two workers, a single arrival and weakly fair service and stop,
  plus the unguarded availability and guarded deferral counterexamples.
  Neither separate model proves the combined native schedule.
  The wire probe does not force every handoff or bound dispatch time.

## How many more reads?

Each binary passed 52 pairs with 13,882,612 wire bytes. The reader
change raised positive TCP reads from 835 to 1,448. The 4 KiB chunk
series alone accounted for 553 of those 613 additional reads. These
[8 KiB](eight.jsonl) and [4 KiB](four.jsonl) observations include
successors. Separate [8 KiB](eight-credit.jsonl) and
[4 KiB](four-credit.jsonl) controls passed all eight credit schedules.

| Reader | Request lines | Field lines | Fixed | Single chunk | 4 KiB chunks | Distinct from refill width |
|---|---:|---:|---:|---:|---:|---:|
| 8 KiB | 7 | 7 | 118 | 116 | 587 | 151 |
| 4 KiB | 12 | 12 | 142 | 142 | 1140 | 164 |

The [older unstaged reads](../visit/) provide a measured negative
control. Their payload checks passed. In each archive five cases
fail the added staging check, the 258,049 and 4,194,304 byte fixed
and single-chunk bodies, plus the 65,536 byte single chunk. That
smaller chunk still has the full 4 MiB grant. A fixed body of the
same length uses its actual charge. This is a difference in the
collectors, not an HTTP response failure.

## Both orders on cold listeners

[Forward](first/) ran 8 KiB first on each workload. Codex `root`
ran [reverse](review/) from a separate archive of
[b5e22df6](https://github.com/davidfowl/wirelab/commit/b5e22df68d36ba6aea30c36d8f5a25feb09170d6)
with the same native executables on this host. Use the [same four
cold workloads and limits](../shared_idle/#what-the-checks-cover).
Each fixed, one-byte and partial start runs three periods with eight
grants, eight refusals and twenty independent clients. Partial holds
one byte on each of four fixed and four chunked uploads while the
clients progress. Mixed runs two five-second periods.

Gap is the maximum KiB shortfall against the first quiet RSS plus
10%. Remaining is the same maximum **after** hypothetically
subtracting growth in anonymous huge pages at each later sample.
[Lean](../shared_idle/Gap.lean) checks all 28 comparisons. No such
adjustment enters the verdict. Peaks include active sampling. CPU
is server lifetime per successful reply. GET p99 is the largest
period p99. Driver active CPU and time runnable off CPU belong to
the client thread.

| Order, work, reader | Quiet KiB | Gap | Remaining | Peak / limit KiB | Replies | Server µs/reply | GET p99 ms | Driver CPU / wait ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| first fixed eight | 2540 → 2780 → 2908 | 114 | 114 | 37664 / 67220 | 144 | 10552.8 | 161.26 | 785 / 183 |
| first fixed four | 2528 → 2624 → 2948 | 168 | 168 | 37128 / 67212 | 144 | 14767.4 | 215.94 | 1295 / 179 |
| first tiny eight | 2332 → 2300 → 2340 | 0 | 0 | 5728 / 67216 | 144 | 1119.5 | 23.26 | 52 / 16 |
| first tiny four | 2288 → 2312 → 2304 | 0 | 0 | 5588 / 67216 | 144 | 946.5 | 14.55 | 51 / 21 |
| first partial eight | 2516 → 2408 → 2400 | 0 | 0 | 33432 / 67172 | 144 | 6710.9 | 27.91 | 255 / 108 |
| first partial four | 2504 → 2440 → 2492 | 0 | 0 | 39080 / 67216 | 144 | 9457.0 | 76.43 | 287 / 52 |
| first mixed eight | 4596 → 12228 | 7173 | 0 | 72660 / 67220 | 14030 | 1124.2 | 167.48 | 6444 / 3297 |
| first mixed four | 6412 → 8812 | 1759 | 0 | 58732 / 67216 | 17365 | 960.7 | 59.35 | 6691 / 3248 |
| review fixed four | 2628 → 2872 → 2956 | 66 | 66 | 36724 / 67216 | 144 | 8995.6 | 145.21 | 627 / 185 |
| review fixed eight | 2616 → 2876 → 3064 | 187 | 187 | 37528 / 67224 | 144 | 7703.1 | 87.02 | 464 / 131 |
| review tiny four | 2280 → 2324 → 2320 | 0 | 0 | 5612 / 67220 | 144 | 2453.0 | 15.11 | 78 / 27 |
| review tiny eight | 2244 → 2372 → 2320 | 0 | 0 | 5752 / 67220 | 144 | 3381.8 | 24.25 | 88 / 11 |
| review partial four | 2416 → 2376 → 2768 | 111 | 111 | 32784 / 67212 | 144 | 7841.7 | 241.96 | 577 / 69 |
| review partial eight | 2392 → 2340 → 2352 | 0 | 0 | 39048 / 67224 | 144 | 5583.7 | 26.89 | 221 / 115 |
| review mixed four | 4844 → 10828 | 5500 | 0 | 50268 / 67216 | 7443 | 1756.5 | 447.32 | 6041 / 3466 |
| review mixed eight | 6572 → 12536 | 5307 | 0 | 57980 / 67224 | 14148 | 1011.0 | 135.47 | 6130 / 3755 |

**Keep the shipping server unchanged.** All four fixed starts
missed the original 10% quiet growth limit. The smaller reader
needed 168 KiB more savings in the first order and 66 KiB in
reverse. The 8 KiB reader needed 114 and 187 KiB respectively.
None of the twelve fixed quiet samples had any reported anonymous
huge pages.

The first fixed pair started with 29 readers on each listener. At
the worst later reading the original width had added eleven and
the smaller width only five. But unnamed mappings marked `nh`
grew 368 and 420 KiB resident respectively. Reader count includes
probes. It tracks cumulative positive non-main task reads, not the
number of live readers or handler calls. These [forward](first/quiet.jsonl)
and [reverse](review/quiet.jsonl) mapping totals cannot identify
individual allocations. The smaller buffer is neither a cap on
allocator retention nor a reliable way to reduce late first use.

The 4 KiB listener missed five of eight starts. The 8 KiB listener
missed four. Both missed both mixed starts and the smaller reader
also missed the reverse partial schedule. Only the 8 KiB forward
mixed start exceeded peak. Keep the driver's 72,544 KiB and larger
72,660 KiB sampled value against a 67,220 KiB allowance. Both live
series and the [replay](replay.py) exit 1 on these misses.

Fixed and paused CPU per reply and GET p99 increased on the smaller
reader in both orders. Tiny moved the other way. Mixed peaked lower
in both orders but CPU and p99 reversed. The smaller listener served
17,365 versus 14,030 mixed replies forward and only 7,443 versus
14,148 in reverse. The driver waited 3.2–3.8 seconds runnable per
mixed start. Do not infer a speedup from these shared-host samples.

All 44 periods recovered 32 MiB credit, two sockets and 66 threads.
They recorded 54,714 checked successes, 538 refusals, 235 cuts,
4,503 resets and zero response errors. Every mixed steady client
completed at least 146 checked GETs per period. The slowest small
GET took 776.52 ms. Up to 584 ms separated active samples, so short
peaks can escape. [Poll replay](../process_pages/quiet.py) inferred
five to seven polls across all 36 fixed-count periods, assuming each
planned request was consumed once and no other matching reads.
It cannot reconstruct mixed cadence or prove cleanup ran.
CSV replay cannot recover unrounded latency or the exit handshake.

Do not go smaller on this evidence. Next isolate which pages remain
after guarded cleanup under the unchanged 8 KiB reader. Compare
heap segment turnover against stack residency at constant reader
coverage before paying for more refills. No warmup, sustained load,
shipping change or deployment qualification.

## Reproduce

WireLab c49d9c92, Linux x86-64, native Rattle
`3237c1496bb7566637d2bacf51c67d8c984d4e56`. Reuse
[the combined binary](../shared_idle/#reproduction) unchanged.
Both input trees before patching match
`da4732ba31fa066cde30adc8c03626357a8a0e5d` in src/rattle.
For the 4 KiB build we checked source inputs and the recorded
Bazel graph with `evidence/check-rattle-plan.py`, then ran native
http11 Interface through Typing and soak Bodies through Publish.
This trusts the cached component outputs, graph extraction and
pinned toolchain. Each executable matched its compiler verdict.
Replay pins archived digests and requires matching executables
across the socket, credit and timed checks in a fresh comparison.

To use full builds, start at the repository root with tools beside
the checkout. Keep each result on failure. Namespace creation was
denied here. We omitted `python tools/netns.py` and used exclusive
ephemeral loopback under the shared timing lock on CPUs 2–4.

```bash
source env.sh
w=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
mkdir -p ../scratch/wire
for arm in eight four; do
    mkdir "$out/$arm"
    git archive c49d9c92 src/rattle | tar -xC "$out/$arm"
    for patch in parked_collect/charged shared_stage/shared idle_return/idle keep_one/guard; do
        git -C "$out/$arm" apply "$PWD/$w/$patch.patch"
    done
    if [ "$arm" = four ]; then
        git -C "$out/$arm" apply "$PWD/$w/guarded_visits/bare.patch"
    fi
    (cd "$out/$arm/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    exe="$out/$arm/src/rattle/bazel-bin/soak"
    cmp "$exe" "$exe.verdict"
done
run_trial() {
    flock ../scratch/wire/timing.lock taskset -c 2-4 python tools/netns.py python -B -u -m "$@"
}
eight="$out/eight/src/rattle/bazel-bin/soak"
four="$out/four/src/rattle/bazel-bin/soak"
run_trial "$m.visit.probe" "$out/run" "$eight" "$four"
for arm in eight four; do
    run_trial "$m.room.eight.refund.parked.capture" Rattle "$out/$arm/src/rattle/bazel-bin/soak" >"$out/run/$arm-credit.jsonl"
done
run_trial "$m.guarded_visits.capture" "$eight" "$four" "$out/run/first"
run_trial "$m.guarded_visits.capture" "$eight" "$four" "$out/run/review" --reverse
python -B -m "$m.guarded_visits.replay" "$out/run"
```

Offline archive and model checks use Lean 4.19.0 and the pinned TLC jar.

```bash
source env.sh
w=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
lean -DwarningAsError=true "$w/guarded_visits/Reader.lean"
lean -DwarningAsError=true "$w/shared_stage/Stage.lean"
lean -DwarningAsError=true "$w/keep_one/Guard.lean"
python -B -m "$m.idle_return.model.check"
python -B -m "$m.room.eight.refund.parked.model.check"
python -B -m unittest "$m.guarded_visits.test_reader" "$m.visit.test_visit"
python -B -m "$m.guarded_visits.replay"
```
