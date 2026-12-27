# Does guarded idle release make the shared upload stage viable?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) · [Shared stage](../shared_stage/) · [Keep one free](../keep_one/)

## Expected behavior before measurement

Keep the ordinary owning API, prior grants through completion,
fixed and chunked decoding, ordered successors, all 64 workers and
the existing shutdown decisions. Keep the 32 MiB credit limit,
startup plus 64 MiB peak, first quiet RSS plus 10%, two-second
small GET deadline and per-client progress. No extra settlement,
warmup, barrier or sustained load. Keep all earlier failures.

On an isolated copy combine the shared stage for large bodies with
guarded idle return. A worker may return unused pages after 500 ms
of inactivity only if at least one other worker is still counted
as waiting. A single worker skips this return. The server changes
no request handling or scheduling in response to measurement probes.

Expect lower peaks than ordinary during large uploads and lower
quiet residency than staging alone. A smaller denominator can still
fail growth. Compare both orders, retain the one-byte negative
control, and reject promotion on a miss.

## Which change earned its cost?

**Keep both patches experimental.** The combined server cut mixed
peaks from 90,256 and 96,392 KiB to 54,444 and 54,620 KiB. It used
less memory at every quiet sample than either alternative in each
matched order. It still missed the 10% growth limit on **four of
eight starts**. Those were first fixed, first mixed, reverse partial
and reverse mixed. Even the simpler shared stage missed twice,
first mixed and reverse tiny. Ordinary missed seven starts, including
two mixed peak failures. Both series exited 1. Keep the
[earlier misses](../shared_stage/) and [cold GET evidence](../cold_get/).

[First](first/work/samples.csv) ran ordinary, shared, both for each
workload. Codex `root` ran [review](review/work/samples.csv) in reverse
build order from a separate archive of [2ae3f83c](https://github.com/davidfowl/wirelab/commit/2ae3f83c0104523883e20704ae2bc237c8c84cb1)
on this host with the same executables. Growth compares the highest
later quiet RSS against the first reading of each new listener.
CPU covers the entire server process per counted successful reply.
The driver column separates active thread CPU from time runnable
but off CPU. GET p99 is the highest period p99 for small requests.

| Series, work, build | Quiet RSS KiB | Growth % | Peak KiB | Server µs/reply | GET p99 ms | Driver CPU / wait ms |
|---|---|---:|---:|---:|---:|---:|
| first fixed ordinary | 32640 → 46848 → 52944 | 62.2 | 52944 | 11228.4 | 343.22 | 1387 / 356 |
| first fixed shared | 36908 → 37744 → 38392 | 4.0 | 38392 | 8907.9 | 138.95 | 1066 / 249 |
| first fixed both | 2608 → 2880 → 4908 | 88.2 | 37168 | 9020.4 | 135.25 | 709 / 144 |
| first tiny ordinary | 3652 → 3752 → 4140 | 13.4 | 4140 | 1694.3 | 28.12 | 91 / 22 |
| first tiny shared | 3716 → 3972 → 4032 | 8.5 | 4032 | 1751.1 | 117.94 | 101 / 30 |
| first tiny both | 2304 → 2324 → 2292 | 0.9 | 7736 | 713.3 | 16.09 | 54 / 9 |
| first partial ordinary | 37332 → 38192 → 44784 | 20.0 | 44784 | 4263.6 | 12.69 | 240 / 189 |
| first partial shared | 36972 → 37616 → 38600 | 4.4 | 38600 | 5234.8 | 54.12 | 252 / 95 |
| first partial both | 2588 → 2500 → 2460 | -3.4 | 39176 | 6501.6 | 20.75 | 312 / 59 |
| first mixed ordinary | 73780 → 90256 | 22.3 | 90256 | 1126.1 | 111.7 | 6339 / 3440 |
| first mixed shared | 40032 → 46528 | 16.2 | 46528 | 1337.3 | 161.71 | 6473 / 3098 |
| first mixed both | 7068 → 12216 | 72.8 | 54444 | 1085.1 | 135.86 | 6439 / 3399 |
| review fixed both | 2688 → 2728 → 2884 | 7.3 | 37104 | 11658.5 | 152.85 | 925 / 254 |
| review fixed shared | 33156 → 33956 → 34476 | 4.0 | 34476 | 7949.0 | 95.76 | 423 / 160 |
| review fixed ordinary | 33040 → 41316 → 46124 | 39.6 | 46124 | 12315.3 | 206.57 | 1069 / 148 |
| review tiny both | 2296 → 2264 → 2260 | -1.4 | 7684 | 1839.6 | 26.23 | 75 / 30 |
| review tiny shared | 3704 → 3856 → 4084 | 10.3 | 4084 | 1079.8 | 30.9 | 77 / 23 |
| review tiny ordinary | 3700 → 3996 → 4064 | 9.8 | 4064 | 2011.7 | 47.68 | 120 / 26 |
| review partial both | 2552 → 2684 → 4792 | 87.8 | 33224 | 13617.7 | 45.45 | 743 / 148 |
| review partial shared | 37020 → 38148 → 38680 | 4.5 | 38680 | 6364.3 | 20.4 | 167 / 154 |
| review partial ordinary | 30996 → 36908 → 48756 | 57.3 | 48756 | 8462.6 | 26.03 | 370 / 162 |
| review mixed both | 4340 → 14792 | 240.8 | 54620 | 1469.8 | 179.31 | 6538 / 3732 |
| review mixed shared | 52604 → 55268 | 5.1 | 55268 | 1117.2 | 135.86 | 6090 / 3726 |
| review mixed ordinary | 80476 → 96392 | 19.8 | 96392 | 1457.3 | 227.15 | 5264 / 4442 |

Across all 66 periods, there were 79,628 counted successful replies,
852 refusals, 354 cuts, 6,703 resets and zero response errors. Each
quiet sample recovered 32 MiB credit with two sockets and 66 threads.
The slowest small GET took 845.36 ms. Every mixed steady client
completed at least 104 requests in each period. The combined mixed
starts served 15,285 and 11,082 counted replies against ordinary's
14,583 and 9,967. Combined mixed CPU per reply fell in one order and
rose in the other. GET p99 also reversed. Mixed workloads vary with
progress, and the driver waited 3.1–4.4 seconds per mixed start.
The longest gap between active samples was 653 ms. A transient peak
could escape. These short shared-host runs do not establish a speedup.

Guarded release trades reuse for much lower quiet memory. Both tiny
starts stayed under the growth limit but peaked higher than the other
builds. Both partial starts cost more server CPU per reply than either
alternative. Under these fixed inputs, the shared stage alone retained
roughly 33–39 MiB after full and paused uploads with little further
growth. The combination kept less than 5 MiB after those uploads,
leaving much less room for variation under the unchanged rule.

## How much could huge pages explain?

The [first](first/quiet.jsonl) and [reverse](review/quiet.jsonl)
observations read the listener's Linux smaps totals just after the
usual quiet VmRSS, then task counters. `nh` groups unnamed mappings
with no-huge-page advice. These can include stacks and local heaps.
Count non-main tasks with positive cumulative `rchar`, including reads
for health and settlement. Identities and start times must stay stable
during capture. Positions survive in the archive, task IDs do not.
[Tests](test_replay.py) reject counter regression but a common permutation
passes. Unlike the [cold GET test](../cold_get/), these mixed results
do not reconcile every byte. No page or upload can be assigned to a
worker from these totals. Scans are sequential, can disturb scheduling
and do not measure live allocations or cumulative allocated bytes.

[Gap.lean](Gap.lean) proves the minimum whole KiB reduction needed at
a later sample for a **fixed** first reading. It also bounds the
shortfall if at most the increase in reported anonymous huge pages
could be saved. [Replay](replay.py) checks both numbers against Lean
for all 42 later samples. Compute each deficit before taking maxima.
This is a conditional arithmetic bound. No memory is discounted in the
actual verdict and a real change could affect the first reading too.

| Combined miss | First → later KiB | AnonHugePages KiB | New readers by worst reading | Worst gap KiB | Remaining gap KiB |
|---|---|---|---:|---:|---:|
| First fixed | 2608 → 2880 → 4908 | 0 → 0 → 2048 | 0 | 2040 | 12 |
| First mixed | 7068 → 12216 | 2048 → 8192 | 4 | 4442 | 0 |
| Reverse partial | 2552 → 2684 → 4792 | 0 → 0 → 2048 | 17 | 1985 | 0 |
| Reverse mixed | 4340 → 14792 | 0 → 10240 | 6 | 10018 | 0 |

The counterexample is first fixed. All three readings had 37 readers.
The last reading would fit at 2,860 KiB if the extra 2,048 KiB entirely
disappeared. The middle reading still needs **12 KiB** to fit the
2,868 KiB integer limit. Its `nh` RSS rose 272 KiB. In contrast, first
mixed had 996 KiB less `nh` RSS while the anonymous huge-page total
rose 6,144 KiB. A zero remaining gap only means the increase is large
enough in principle.

The pinned [local heap](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/local.rt#L280-L305)
can request whole huge-page segments after earlier use. That source
permits this explanation but does not identify these mappings. A useful
next control would vary huge-page use for the listener process alone,
with the same driver, workers, cold limits and startup measurements.
Retain the fixed middle-reading miss even if that control helps mixed
traffic.

## What the checks cover

Run [capture](capture.py) on fresh native listeners with the original
[fixed](../../retention/fixed.py), [tiny and paused](../allocation/measure.py)
and [mixed](../../../run.py) workloads. Fixed, tiny and partial have
three periods of eight grants, eight refusals and 20 clients completing
two requests each. Fixed includes 1 MB downloads, tiny uses one-byte
chunked uploads and two echoes. Partial withholds all but the first byte
of each of four fixed and four chunked uploads during the echoes. It
checks for zero remaining credit while paused, then all replies,
successor markers and refunds. Mixed uses two five-second periods with
the original concurrent lanes. Preserve all active sampled peaks and the
original driver verdict, including clean exit. Replaying the CSV cannot
recover unrounded latency, raw wire data or the child's exit status.

[Shared staging](../shared_stage/shared.patch) reserves only after
accepting decoded bytes. A grant above 258,048 bytes begins locally up to
32 KiB, then requests at most 524,192 bytes, then the full charge if
needed. The socket can park with both vector and reservation still
owned. [Idle return](../idle_return/idle.patch) adds one 500 ms timeout
after real work. The [guard](../keep_one/guard.patch) atomically claims a
cleanup only when more than one worker is counted as available. The
[release](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc/kept.rt#L82-L91)
can unmap shared blocks as well as empty heap segments. The shared stage
can save remaps and the guarded release can forfeit reuse.

* [Stage.lean](../shared_stage/Stage.lean) bounds requested capacity for
  monotone accepted lengths, stable grants, exact capacities, eight
  minimum slots and no overflow. [Guard.lean](../keep_one/Guard.lean)
  proves cleanup alone cannot claim the last free worker under atomic
  test-and-decrement. It excludes dispatch and stop. Neither proves
  resident size, native code generation or timing.
* TLC reran [IdlePool](../idle_return/model/IdlePool.tla) with two
  workers, one arrival and weakly fair service and shutdown. The guarded
  model with skips explored 89 distinct states. The unguarded arrival
  with nobody ready and a guarded deferral remain counterexamples.
  A counted waiter may already have another event.
  [Parked](../room/eight/refund/parked/model/) checked two uploads and
  one refusal, 27 states per completion order, with finite visits,
  eventual tails and weak fairness. All five altered credit transitions
  still fail. These are separate abstractions, without allocator timing
  or a proof of their concurrent composition.
* [Credit checks](both-credit.jsonl) use the built candidate with one
  and four workers and both completion orders. The [mapping traces](both.jsonl)
  compare accepted offsets, offered reads, one 512 KiB map and a remap
  to 4,608 KiB on fresh one-worker listeners. [Timer traces](waits.jsonl)
  separate a successful timeout from a subsequent successful unmap in
  the same worker. The shared-only pair used indefinite waits. The
  combined single worker expired twice with no unmap. In the combined
  pair one worker unmapped 4,608 KiB after the first expiry, then
  reentered an indefinite wait. These controls use the same binaries,
  separately from the timed measurements. Mapping sizes cannot identify
  a vector. The guard does not say when pages will actually be released.

## Reproduction

Native Rattle 3237c149 on Linux x86-64. The [earlier ordinary and shared
builds](../shared_stage/#reproduce-on-linux-x86-64) are unchanged.
The combined executable used the same Rattle source tree
`da4732ba31fa066cde30adc8c03626357a8a0e5d` at 2391602a and all four
patches below. A fresh library Interface through Typing and adapter
Bodies through Publish used the audited Bazel actions with cached
component outputs and pinned compiler. This trusts the action graph
and dependency cache. [Replay](replay.py) pins all three digests for
the archive. Fresh runs must match across controls and both orders.
For full builds from the checkout, with tools beside it, use the
following commands. Run each capture exclusively. Where network
namespaces are denied, this host used coordinated ephemeral loopback
on CPUs 2–4. Both finite comparisons returned 1. Keep each output
when a limit fails.

```bash
source env.sh
w=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
mkdir "$out/run"
for arm in ordinary shared both; do
    mkdir "$out/$arm"
    git archive 2391602a src/rattle | tar -xC "$out/$arm"
    if [ "$arm" != ordinary ]; then
        git -C "$out/$arm" apply "$PWD/$w/parked_collect/charged.patch"
        git -C "$out/$arm" apply "$PWD/$w/shared_stage/shared.patch"
    fi
    if [ "$arm" = both ]; then
        git -C "$out/$arm" apply "$PWD/$w/idle_return/idle.patch"
        git -C "$out/$arm" apply "$PWD/$w/keep_one/guard.patch"
    fi
    (cd "$out/$arm/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    exe="$out/$arm/src/rattle/bazel-bin/soak"
    cmp "$exe" "$exe.verdict"
done
ordinary="$out/ordinary/src/rattle/bazel-bin/soak"
shared="$out/shared/src/rattle/bazel-bin/soak"
both="$out/both/src/rattle/bazel-bin/soak"
python tools/netns.py python -B -m "$m.shared_idle.capture" "$ordinary" "$shared" "$both" "$out/run/first"
python tools/netns.py python -B -m "$m.shared_idle.capture" "$ordinary" "$shared" "$both" "$out/run/review" --reverse
python tools/netns.py python -B -m "$m.shared_idle.waits" "$shared" "$both" >"$out/run/waits.jsonl"
python tools/netns.py python -B -m "$m.room.eight.refund.parked.capture" Rattle "$both" >"$out/run/both-credit.jsonl"
python tools/netns.py python -B -m "$m.shared_stage.probe" --capture "$both" >"$out/run/both.jsonl"
python -B -m "$m.shared_idle.replay" "$out/run"
```

Offline checks use the pinned Lean and TLC tools and preserve all
failed outcomes. TLC needs its usual local JVM facilities.

```bash
source env.sh
w=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
lean -DwarningAsError=true "$w/shared_stage/Stage.lean"
lean -DwarningAsError=true "$w/keep_one/Guard.lean"
python -B -m "$m.idle_return.model.check"
python -B -m "$m.room.eight.refund.parked.model.check"
python -B -m "$m.shared_idle.replay"
python -B -m unittest "$m.shared_idle.test_replay" "$m.shared_stage.test_stage" \
    "$m.parked_collect.test_collect" "$m.keep_one.test_guard" "$m.cold_get.test_replay"
```
