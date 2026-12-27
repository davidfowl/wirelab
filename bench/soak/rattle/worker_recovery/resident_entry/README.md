# Can an upload leave its worker heap when it leaves the worker?

Expected behavior for [#257](https://github.com/davidfowl/wirelab/issues/257).
Compare the shipping listener after the [shutdown handoff fix](../../../../../tests/server/shutdown/quiet/transfer/)
with an isolated implementation. Start with the [shared stage and
guarded idle return](../shared_idle/). When a large upload pauses
with two to four reader widths already accepted, grow a still-local
body into the first mapped class exactly once, before publishing
the paused state. A different worker may finish the upload. The
original worker must remain able to return unused local pages.
No reservation on an empty upload. Do not change a body already
in a mapped class, small grants, or a request that never pauses.

RFC 9112 §§6.3, 7.1 and 9.3 require accurate message boundaries
and ordered reuse. Keep accepted bytes, remaining budget and parser
state together. Hold one admission charge until the response completes
or the request ends. Preserve the 16× payload capacity bound at the
4 MiB benchmark limit, with an eight-byte minimum allocation. Keep
the earlier local and mapped direct read boundaries.

Use all 64 workers, unmodified cold inputs, no extra settlement or
warmup, 32 MiB credit, first quiet sample plus 10%, startup plus
64 MiB peak, two-second small GET limit and per-client progress.
Reject on any miss. Compare both orders. Include short uploads that
cannot use the new branch, and a separate forced pause that can.
Leave the shipping listener, #323 sources and toolchain untouched.

## Which path changed?

At 9624ea8b the [session](https://github.com/davidfowl/wirelab/blob/9624ea8b/src/rattle/src/lib.rs#L1306-L1319)
parks the body, cursor and partial line together. Any worker may
resume them. The [prior shared stage](../shared_stage/) keeps a
large grant local through 32,768 bytes. A suspended body in this
range can still occupy its allocating worker's heap across a trim.
An [earlier live-object experiment](../poll_storage/) often retained
more memory by keeping one small allocation live between bursts.

In a disposable copy, [prepare_handoff](park.patch) runs after the
request has parted and before publishing the paused upload. With a
grant above 258,048, at least 16,384 decoded bytes and capacity no
greater than 32,768, request capacity min(grant, 262,144) on the same
vector. It can cost a copy of the existing prefix. The reason for
the threshold is just arithmetic. Sixteen times 16,384 is 262,144.
Even a grant one byte above the last local class can pay for a
nonlocal allocation. Preserve the old direct-read limit through
32,768, including the first read that crosses it. A buffered refill
can cross. The old append path controls further growth.

At native Rattle 3237c149, compare the
[block cutoff](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc.rt#L17-L24),
[mapping unit](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/size.rt#L23)
and [empty-page test](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/local.rt#L710-L756).
A 256 KiB capacity request can map 512 KiB. Capacity, physical
allocation and resident memory are different quantities. Other
live objects can still prevent a page return.

## What actually changed at a pause?

On fresh one-worker listeners, send Expect, wait for 100 Continue,
send the prefix, then withhold the tail until a second socket gets
a credit response. A single worker must be free to serve this probe.
For the 16,384-byte cut send another 16,384, require the same held
credit again, then finish. Check the exact checksum and length, a
full refund on a successor on that socket, EOF on both and clean
stop. The 50 ms pause permits scheduling. Wire success cannot
identify the allocator owner or force a change of worker.

The [shipping](shipping-trace.jsonl) and [candidate](handoff-trace.jsonl)
binaries used in the cold tests also ran this separate trace.
[Previous](previous-trace.jsonl) is the archived shared-stage and
guarded-return executable at 2391602a, before #338 and #339.
It is a third control for the allocation path alone. Each cell
shows the first 512 KiB map at cumulative positive TCP bytes,
including headers and probes, followed by total positive reads.
The chunked and fixed tests have 300,000 payload bytes. Small
uses a fixed 258,048-byte body.

| Prefix | Shipping | Previous | Handoff |
|---|---:|---:|---:|
| Fixed 16,383 | 190571 / 12 | 41067 / 14 | 41067 / 14 |
| Fixed 16,384 twice | 146571 / 18 | 41099 / 15 | 16461 / 20 |
| Fixed 32,768 | 210028 / 13 | 41068 / 14 | 32845 / 19 |
| Chunked 16,383 | 73846 / 14 | 41078 / 16 | 41078 / 16 |
| Chunked 16,384 twice | 90262 / 17 | 41110 / 17 | 16472 / 22 |
| Chunked 32,768 | 90231 / 15 | 41079 / 16 | 32856 / 21 |
| Small 16,384 twice | 155787 / 14 | none / 20 | none / 20 |

All 21 exchanges passed. Only the candidate showed a map at each
of the four eligible prefix boundaries. The second pause never
added a second such map. At both eligible cuts the candidate
needed five more reads than the previous build. Socket segmentation
can change this cost. A map of the same size for something else
at the same byte offset is indistinguishable. Logs omit addresses,
socket identities and payloads. The [check](paused.py) assumes
the two sockets were read in the planned order. A non-8 KiB
offer crossing the old direct limit fails in both staged builds.
An 8 KiB direct offer and an 8 KiB refill are indistinguishable.

## Did the candidate recover memory?

**Reject both builds.** All eight shipping starts and five of eight
handoff starts missed quiet growth. Both shipping mixed starts
also missed peak. On first mixed the candidate exceeded the peak
limit by 172 KiB at the driver and 288 KiB at the sampler.
Active VmRSS and VmHWM both reached 67,508 KiB there. The rollup
reported 67,512. All three sampled peak failures coincide with
driver failures. Neither instrument gives a continuous maximum.

[First](first/work/samples.csv) used shipping first in each pair.
Reviewer `root` reversed each pair in a [separate archive](review/work/samples.csv)
of f71d2ac2 with matching binaries and compiler verdicts. Both
orders used the same Linux host and CPUs 2–4. Both exited 1.
The [original workloads](../shared_idle/#what-the-checks-cover) have
three periods per fixed, tiny or partial start and two per mixed
start. None force the early mapping in a timed trial. No counters
in the listener establish how often the branch ran.

The [first](first/quiet.jsonl) and [reverse](review/quiet.jsonl)
snapshots show anonymous huge pages, RSS of unnamed mappings
marked `nh` and tasks first observed reading in each period.
Gap is the largest whole KiB saving needed to pass growth at a
later sample, keeping the measured baseline. Residual first removes
any increase in huge pages at **each** later sample, then takes the
worst remaining gap. Splitting a huge page may free no memory at
all. No subtraction applies to the verdict. Driver peak includes
settlement. The asynchronous sampler reads during work, including
the cumulative high-water mark.

| Order, workload, arm | Quiet KiB | Huge KiB | nh KiB | First readers | Gap / residual KiB | Driver / sampler / limit KiB |
|---|---|---|---|---|---:|---:|
| first fixed shipping | 30996 → 52472 → 58552 | 0 → 0 → 0 | 5996 → 9892 → 12696 | 28 → 10 → 2 | 24457 / 24457 | 58552 / 58548 / 67244 |
| first fixed handoff | 2552 → 2836 → 2872 | 0 → 0 → 0 | 1536 → 1820 → 1856 | 28 → 10 → 1 | 65 / 65 | 37288 / 37504 / 67216 |
| first tiny shipping | 3708 → 4536 → 4720 | 0 → 0 → 0 | 2692 → 3520 → 3704 | 38 → 14 → 2 | 642 / 642 | 4720 / 4716 / 67120 |
| first tiny handoff | 2296 → 2260 → 2280 | 0 → 0 → 0 | 1284 → 1248 → 1268 | 37 → 0 → 1 | 0 / 0 | 5368 / 5688 / 67216 |
| first partial shipping | 27684 → 41140 → 54556 | 0 → 0 → 0 | 5444 → 8416 → 9932 | 37 → 6 → 0 | 24104 / 24104 | 54556 / 54552 / 67220 |
| first partial handoff | 2644 → 2556 → 2328 | 0 → 0 → 0 | 1624 → 1536 → 1308 | 37 → 3 → 2 | 0 / 0 | 33500 / 33576 / 67224 |
| first mixed shipping | 78744 → 93204 | 0 → 0 | 34704 → 42704 | 61 → 3 | 6586 / 6586 | 93204 / 93200 / 67136 |
| first mixed handoff | 4956 → 14644 | 0 → 10240 | 3936 → 3384 | 62 → 0 | 9193 / 0 | 67396 / 67512 / 67224 |
| review fixed handoff | 2572 → 2784 → 4928 | 0 → 0 → 2048 | 1556 → 1768 → 1864 | 29 → 6 → 3 | 2099 / 51 | 36984 / 37268 / 67220 |
| review fixed shipping | 36440 → 40952 → 52488 | 0 → 0 → 0 | 5908 → 9208 → 12856 | 29 → 14 → 2 | 12404 / 12404 | 52488 / 52484 / 67216 |
| review tiny handoff | 2296 → 2252 → 2268 | 0 → 0 → 0 | 1280 → 1236 → 1252 | 38 → 0 → 0 | 0 / 0 | 7480 / 7680 / 67220 |
| review tiny shipping | 3648 → 3960 → 4168 | 0 → 0 → 0 | 2636 → 2948 → 3156 | 37 → 4 → 3 | 156 / 156 | 4168 / 4164 / 67216 |
| review partial handoff | 2552 → 2636 → 4584 | 0 → 0 → 2048 | 1536 → 1620 → 1520 | 38 → 4 → 1 | 1777 / 0 | 30848 / 31004 / 67220 |
| review partial shipping | 26032 → 39392 → 42928 | 0 → 0 → 0 | 5700 → 9052 → 9804 | 38 → 8 → 1 | 14293 / 14293 | 42928 / 42924 / 67216 |
| review mixed handoff | 5000 → 13096 | 0 → 8192 | 3984 → 3888 | 64 → 0 | 7596 / 0 | 54316 / 54484 / 67220 |
| review mixed shipping | 69244 → 99292 | 0 → 0 | 36164 → 44356 | 56 → 8 | 23124 / 23124 | 99292 / 99288 / 67216 |

CPU covers the server process per checked success. GET p99 is the
worst period p99. Driver CPU and runnable wait cover its active
thread. Mixed uses a fixed duration. Reply totals can differ.

| Order, workload, arm | Replies | Active replies/s | Active CPU µs/reply | Total CPU µs/reply | GET p99 ms | Driver CPU / wait ms |
|---|---:|---:|---:|---:|---:|---:|
| first fixed shipping | 144 | 116.7 | 9561.1 | 10317.9 | 199.36 | 671 / 454 |
| first fixed handoff | 144 | 289.4 | 4334.6 | 5535.6 | 51.69 | 259 / 199 |
| first tiny shipping | 144 | 817.9 | 566.7 | 1054.9 | 18.35 | 85 / 51 |
| first tiny handoff | 144 | 1230.1 | 357.1 | 887.9 | 17.53 | 56 / 34 |
| first partial shipping | 144 | 206.2 | 4541.0 | 5357.3 | 19.15 | 344 / 146 |
| first partial handoff | 144 | 197.6 | 6505.6 | 7651.8 | 26.64 | 270 / 223 |
| first mixed shipping | 17857 | 1455.6 | 786.5 | 794.1 | 69.66 | 5411 / 4712 |
| first mixed handoff | 13703 | 926.0 | 1012.9 | 1021.0 | 185.82 | 6093 / 3706 |
| review fixed handoff | 144 | 117.0 | 11141.4 | 12383.7 | 146.41 | 840 / 290 |
| review fixed shipping | 144 | 134.1 | 10259.6 | 11122.0 | 207.92 | 688 / 309 |
| review tiny handoff | 144 | 944.7 | 702.0 | 2133.5 | 25.26 | 74 / 26 |
| review tiny shipping | 144 | 1569.1 | 332.0 | 651.9 | 17.51 | 45 / 13 |
| review partial handoff | 144 | 181.2 | 7898.1 | 8711.5 | 31.89 | 482 / 82 |
| review partial shipping | 144 | 291.7 | 4666.3 | 5420.4 | 18.5 | 309 / 54 |
| review mixed handoff | 17241 | 1397.3 | 913.5 | 919.6 | 112.64 | 7075 / 2720 |
| review mixed shipping | 23325 | 1890.7 | 645.4 | 650.8 | 59.67 | 6984 / 2768 |

In both mixed candidate starts every reader in period two had
already read in period one. Huge pages increased 10,240 and
8,192 KiB while `nh` fell 552 and 96 KiB. The arithmetic residual
is zero for these starts. For fixed, removing all additional huge
pages would still leave gaps of 65 and 51 KiB. Even the first
fixed candidate's middle reading of 2,836 KiB exceeds the
2,807.2 KiB limit. A smaller heap at first quiet can leave a much
smaller margin.

Active rate divides successful replies by the sum of the driver's
active wall times, including completion of the waves. Active server
CPU uses the corresponding process deltas. Both exclude quiet time
and the settlement exchange. Total CPU includes the entire child
lifetime. In first mixed, 17,857 replies in 12.268 active seconds
fell to 13,703 in 14.799. In reverse, 23,325 in 12.337 fell to
17,241 in 12.339. In both orders the candidate used more active
server CPU per reply and had a worse GET p99. The driver also
spent seconds runnable without running. These are shared-host
observations, with different completed work, and cannot separate
a particular server delay from client scheduling.

Across 44 periods there were 73,854 successes, 5,414 resets,
240 cuts, 593 refusals and zero unexpected errors. The slowest
small GET took 627.71 ms. Every mixed steady client completed at
least 255 requests per period. The longest sampler gap was
408.10 ms rounded up. The replay preserves progress checks and
cannot recover unrounded wire times or recheck a child's exit.

The [historical guard and shared stage](../shared_idle/) missed
growth four times in eight starts with mixed peaks of 54,444 and
54,620 KiB. These were different builds at a different time.
The new comparison against shipping changes staging and reclamation
as well as the pause. Compare the same current guarded build with
and without the extra reservation before attributing a saving to
it. The additional reads at forced pauses warrant checking the
cost of the intermediate capacity before another rollout decision.

The shipping result here includes #339. During collection #323
changed the Rattle session in 83ef9cd4. The public path still uses
the ordinary dispatch but the compiled source changed. Rebuild
both arms against a fresh audited graph before applying conclusions
to that revision. No shipping changes or sustained runs here.

## What do the checks cover?

* [Park.lean](Park.lean) checks requested capacities through arbitrary
  nondecreasing accepted lengths and repeated parks. It proves at
  most one promotion, the limit max(8,16 × accepted) for benchmark
  grants, the grant bound with an eight-byte floor, and the local
  direct-read restriction. A direct read cannot outgrow the vector.
  Running it on the trace cases checks whether the first park should
  promote and that repeating the same park requests no additional
  capacity. It uses a representative capacity equal to the decoded
  prefix. The proof of `first` shows eligibility on every possible
  initial local capacity for those large grants. The command does
  not measure actual vector capacity. It assumes successful exact
  growth requests, no overflow, stable grants, no hidden resizing,
  and preservation of contents by reserve. The allocator can
  supply additional storage. The proof gives no RSS bound.
* [Parked](../room/eight/refund/parked/model/) treats the local
  capacity change before publication as an internal step. TLC
  retained 27 states per completion order and all five bad transitions
  for two uploads, one worker and one refusal. Assume finite pauses,
  eventual tails, and weak fairness. The [native checks](shipping-credit.jsonl)
  and [candidate checks](handoff-credit.jsonl) used one and four
  workers and both completion orders. They replay against the
  [credit projection](../room/eight/refund/parked/). This does not
  model allocator delays or cross-thread freeing.
* [Guard](../keep_one/Guard.lean) leaves at least one counted
  worker when reclamation alone competes. [IdlePool](../idle_return/model/)
  checked 89 states with skips under weakly fair service and stop,
  for two workers and one arrival. The unguarded zero-available
  schedule and guarded deferral both still occur as expected.
  Dispatch can race the claim. A sole waiter can skip a return
  indefinitely. The models are separate and do not prove the
  composed native execution.
* [The first timer check](handoff-exit.jsonl) exited 1 with
  `missing final wake`. On one of two workers a 4,718,592-byte
  unmap followed a timeout. The next successful indefinite wait
  was followed by another 2,104-byte unmap. The inherited check
  requires the final event on every thread to be a wait. Removing
  that last unmap in [a controlled copy](test_entry.py) alone makes
  it pass. Keep the complete rejected trace. The observation does
  not identify what was unmapped. [Shipping](shipping-waits.jsonl)
  had only indefinite waits. Open-peer stop took 114.44 ms on
  shipping and 115.45 ms on the initial candidate probe.
  [One repeat](handoff-waits.jsonl) passed the same check and
  stopped in 114.22 ms. The rejection remains in the replay.
* [Replay](replay.py) retains each driver verdict, active sampling,
  per-client progress, the [gap calculation](../shared_idle/Gap.lean)
  for every later reading including the middle one, and the
  [fixed-count poll bound](../process_pages/quiet.py). The last
  assumes each planned request was read once with no unrelated
  reads of matching size. It cannot infer mixed polling. Separate
  VmRSS, mapping and reader snapshots can disagree. Reader counts
  include probes and cannot identify a parked body.

## Reproduction

Linux x86-64, native Rattle 3237c1496bb7566637d2bacf51c67d8c984d4e56.
For shipping and handoff start from WireLab 9624ea8b, Rattle tree
`7290769fc71b83b93b99057f8b1168c4fc4deb78`. We checked the
Bazel graph using `evidence/check-rattle-plan.py` from that archive,
verified that room, shutdown and request body participate in the
library actions and that its contracts and typing reach the adapter.
Each build executed library Interface through Typing and adapter
Bodies through Publish with cached unchanged component outputs.
Check each compiler verdict against its executable. This trusts the
cached graph, compiler and dependencies. See [previous](../shared_idle/#reproduction)
for the original guarded binary. Full builds and the same probes
from a checkout with tools next to it follow.

```bash
source env.sh
m=bench.soak.rattle.worker_recovery
p="$m.resident_entry"
w=bench/soak/rattle/worker_recovery
out=$(mktemp -d)
mkdir -p ../scratch/wire "$out/run"
ln -s "$(realpath ../.tools)" "$out/.tools"
for arm in shipping previous handoff; do
    rev=9624ea8b
    if [ "$arm" = previous ]; then rev=2391602a; fi
    mkdir "$out/$arm"
    git archive "$rev" src/rattle | tar -xC "$out/$arm"
    if [ "$arm" != shipping ]; then
        for change in parked_collect/charged shared_stage/shared idle_return/idle keep_one/guard; do
            git -C "$out/$arm" apply "$PWD/$w/$change.patch"
        done
    fi
    if [ "$arm" = handoff ]; then
        git -C "$out/$arm" apply "$PWD/$w/resident_entry/park.patch"
    fi
    (cd "$out/$arm/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    exe="$out/$arm/src/rattle/bazel-bin/soak"
    cmp "$exe" "$exe.verdict"
done
trial() {
    flock ../scratch/wire/timing.lock taskset -c 2-4 python tools/netns.py python -B -u -m "$@"
}
for arm in shipping previous handoff; do
    exe="$out/$arm/src/rattle/bazel-bin/soak"
    trial "$p.control" "$arm" "$exe" --trace >"$out/run/$arm-trace.jsonl"
    if [ "$arm" != previous ]; then
        trial "$m.room.eight.refund.parked.capture" Rattle "$exe" >"$out/run/$arm-credit.jsonl"
        trial "$p.control" "$arm" "$exe" >"$out/run/$arm-waits.jsonl"
    fi
done
a="$out/shipping/src/rattle/bazel-bin/soak"
b="$out/handoff/src/rattle/bazel-bin/soak"
trial "$p.capture" "$a" "$b" "$out/run/first"
trial "$p.capture" "$a" "$b" "$out/run/review" --reverse
python -B -m "$p.replay" "$out/run"
```

Where namespaces are denied, as here, coordinate exclusive loopback
and omit only `python tools/netns.py`. Keep all outputs on any
failure. The two orders should use separate driver checkouts and
the same executables. The one short waits repeat used the same CLI
with a fresh output path.

Offline with Lean 4.19 and the pinned TLC jar from the repository root.

```bash
source env.sh
m=bench.soak.rattle.worker_recovery
w=bench/soak/rattle/worker_recovery
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
lean -DwarningAsError=true "$w/keep_one/Guard.lean"
lean -DwarningAsError=true "$w/shared_stage/Stage.lean"
python -B -m "$m.idle_return.model.check"
python -B -m "$m.room.eight.refund.parked.model.check"
python -B -m unittest "$m.resident_entry.test_entry" "$m.shared_idle.test_replay" \
    "$m.shared_stage.test_stage" "$m.process_pages.test_pages" "$m.poll_storage.test_record"
python -B -m "$m.resident_entry.replay"
```
