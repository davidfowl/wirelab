# Does keeping a poll record across idle returns avoid a larger mapping?

Expected local behavior for #257. A worker with no guest still
uses its original stack record. After the first guest, reuse a
single 12-byte event record across waits. Test whether a live
small allocation can keep an ordinary heap segment useful across
idle returns and reduce later huge-page residency. The control
keeps the same record on the stack throughout.

Keep every guard, timeout, wire rule and ownership check, 64 workers,
the 32 MiB credit, cold 10% growth and startup plus 64 MiB peak checks,
progress, shutdown and all earlier misses. No warmup, forced return
or system policy change. Preserve both absolute and relative RSS
since a larger baseline can hide later growth. These patches run
only in archived copies of the listener.

Use the unchanged [gate comparison](../active_return/capture.py)
and reverse the same order. Its archived label `both` now identifies
the stack control and `hot` the persistent record. **Both** use the
same gated library at 5da678dc, including the keeper correction in
da78d377. The separate `hold` adapter also uses the persistent record.
No earlier executable or result substitutes for a new trial.

The [handoff fix](../../../../../tests/server/shutdown/quiet/transfer/)
landed at 839dbb47 during this comparison. It checks the admission
count under the stop lock. These executables predate that change.
Both arms would need a fresh build and both cold orders to apply
these observations to the changed listener. The separate incoming
Lean, TLC, driver and recorded result checks do not requalify it
for this memory gate.

## Why a small allocation could matter

The [previous mixed miss](../active_return/#what-repeated) added a
2 MiB huge page while the set of observed readers stayed constant.
In a [different retry trial](../return_credit/#decision), none of
20 starts showed a denied cleanup. Repeating a successful cleanup
did not prevent the mixed misses. Look at what happens if a small
segment can stay in use through an otherwise successful cleanup.

In Rattle 3237c149 the
[small segment decision](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/local.rt#L280-L305)
counts how often the local heap needs another small segment. With
an early heap ID that path requests the full 2 MiB after two
ordinary acquisitions. Later heaps need four. The
[runtime](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/runtime/src/pages.rt#L71-L96)
advises huge pages for the full size. The
[ordinary extent](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/size.rt#L6-L18)
is 16 bytes shorter. These are requests, subject to alignment,
[reuse](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/segment.rt#L55-L100)
and kernel policy. No system or process setting changes here.

[The gate library with one option](record.patch) still initializes
a stack record on each outer wait. With [the option on](enable.patch),
the first guest installs a private boxed event record before the
handler. Its worker uses it for subsequent polls until exit. No
new dispatch, lock, notification or cleanup path. All direct handoffs
keep the same worker. An interrupted or empty poll cannot dispatch
stale contents. One live allocation prevents its page from passing
the [empty-page test](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/local.rt#L710-L756).
That could avoid a later acquisition, or keep a much larger segment
resident. The reviewer pointed out that fewer reported huge pages
could also follow a split. Neither the small heap request nor
the observed read counters establish the number of acquisitions.

## What connects the checks to the native builds?

* [Record.lean](Record.lean) bounds installations to one per worker,
  at most 768 requested event bytes across 64 workers. It checks
  which buffer identity is expected at each poll and proves both
  directions of the projected trace check. An armed wait implies
  an earlier guest. After arming, a disarmed waiter still owns the
  same record. Assume stable worker lifetime, allocation success
  and the Linux contract that a successful single-event return
  supplies its entire payload. The proof abstracts kernel writes,
  object layout and compiler translation.
* [The probe](probe.py) traces the two actual timed binaries in
  separate processes. Six credit replies on a reused connection
  have 850 ms pauses. The worker polls at most one event. Raw
  poll storage is compared for equality within each thread, then
  reduced to first-use tokens. No addresses are kept. Check
  a single identity on the stack, a switch at the first finite
  wait on the candidate and no switch back. Check at least six
  expiries across the two workers. A replacement at the same
  address is invisible. Successful advice and unmap calls are
  process observations limited to threads that poll. They do
  not identify an allocation or count resident bytes.
* The untraced stop check uses two workers, eight complete credit
  replies and a 300 ms quiet interval. Keep all eight client
  write sides open until the server exits. Require all EOFs,
  a clean drain and exit before half of two seconds of grace.
  This tests the open-peer behavior of [#338](../../../../../tests/server/shutdown/quiet/).
  Its observer clocks include client scheduling. No inference
  about the held-handler or transfer cases from this probe.
* [TLC](../active_return/Active.tla) rechecked busy accounting and
  absence of pending sleepers at three workers with independent
  returns and with a blocked pool. The [two-worker model](../idle_return/model/)
  handles guard deferral. The [keeper model](../../../../../tests/server/shutdown/quiet/Keeper.tla)
  checks prompt retirement and rest with zero to two seats.
  The private buffer introduces no shared state. These separate
  models assume fair scheduling of the actions named in their
  specifications and omit syscalls, allocator behavior and duration.
  They do not establish a proof of the composed server.
* Cold replay retains every original driver and sampled peak
  decision. The [poll arithmetic](../process_pages/quiet.py)
  assumes each fixed-plan request is consumed exactly once
  without unrelated reads of matching size. It gives no mixed
  cadence. RSS, mapping totals and task counters are successive
  snapshots. A positive `rchar` includes probes. It cannot identify
  a first guest or a record installation.

## Decision

**Reject the persistent poll record.** In [the first fixed run](first/quiet.jsonl)
the stack build needed another 32 KiB of recovery. Reusing the
boxed record increased that shortfall to 176 KiB. The record build
grew 520 KiB in quiet RSS and 520 KiB in the private dirty pages of
unnamed mappings marked `nh` (no huge pages). Their total virtual
size rose by 6,156 KiB. Only three more tasks began reading after
the first period. All 64 records together would ask for less than
1 KiB of payload. These observations are consistent with a small
allocation keeping other pages live. Mapping groups cannot identify
the owners of those pages.

For mixed, both builds had 50 readers at the first cut. The
record already cost another 1,788 KiB of quiet RSS there.
At the second cut its RSS reached 6,488 KiB against 3,944 KiB on
stack. Both passed the relative growth check. Absolute memory
matters even on a pass.

[In the two traces](storage.jsonl), one worker on each side
accounted for all six expiries on that side. Its poll buffer
kept its identity on stack and changed once in the record build.
The other worker never armed a timer. In each process only the
active worker issued successful `MADV_NOHUGEPAGE` calls
among the two pollers, for 2,104 and 2,097,136 bytes. Neither
trace shows a successful unmap on either poller.
The untraced eight-peer quiet drains took 117.06 ms on stack
and 114.37 ms with the record. [All four workers](timers.jsonl)
on the separate held build reached expiry before the second
wave. None of these observations establishes a successful
allocator return in a timed run. A worker can lose the cleanup
claim after a timeout and then wait indefinitely for a guest.

Codex `root` used the same verified native binaries on this host
and [reversed the order](review/work/samples.csv) from a separate
archive of 8fab5651. Each order passed its [one and 64 worker
barriers](review.jsonl) and exited 1 on growth. Replay exits 1
on seven misses in sixteen cold starts. Stack missed two of
eight. The record missed five of eight and had higher quiet
RSS in 21 of the 22 paired workload and period comparisons.
This pairs the plans, with no control over the exact workers
or duration-based request counts.

The exception was reverse mixed. Neither build added a new
reader. In [the stack snapshots](review/quiet.jsonl) the
2,080 KiB increase coincided with 2,048 KiB more in anonymous
huge pages and 32 KiB more in `nh`. The record showed no
anonymous huge pages and ended 244 KiB lower. It also started
1,664 KiB higher. One appearance of a huge page across all
44 cuts cannot show that the record prevents huge pages.
The higher baseline and other misses rule it out as a remedy.
A next experiment should target release of unused pages within
a still-live segment, after establishing which pages the allocator
can safely return. A total segment count alone is insufficient.

Both builds passed both credit orders on one and four workers.
Across 44 cold periods there were 66,353 checked successes,
573 refusals, 240 cuts, 5,420 resets and zero observed reply
errors. Every quiet cut had 32 MiB free, 66 threads and two
sockets. No sampled peak exceeded its limit. Sampling gaps
reached 434.61 ms, so a short peak can escape detection.
The slowest small GET took 478.57 ms. Every steady client
completed at least 297 requests per mixed period.

In both orders the record used more CPU per fixed reply
and less per tiny and partial reply. Mixed costs changed
direction, as did the mixed driver CPU times. The driver also
spent seconds runnable in mixed. No throughput or deployment
conclusion follows from this bounded test. No sustained load ran.

[Tests](test_record.py) reject a missing growth verdict, a lost
sampled peak, switched digests and a buffer change after expiry.
They also show where equality of raw addresses and advice-call
counts fall short. The three TLC runs retained all ten expected
failures, including the gate's missed return and the old keeper's
delayed stop. The 67 targeted tests passed. Codex `root`
independently reproduced the 14 new tests, poll traces on replay
and the seven archived misses at 037d5e84.

First readers include probes. Gap is the largest number of KiB
needed to meet the quiet rule. Residual recomputes the maximum
after subtracting only positive growth in anonymous huge pages
at each later cut, including the middle sample. This calculation
does not alter any observed verdict.

| Order, workload, arm | Quiet KiB | Huge KiB | nh KiB | First readers | Gap / residual KiB | Peak / limit KiB |
|---|---|---|---|---|---:|---:|
| first fixed stack | 2564 → 2776 → 2852 | 0 → 0 → 0 | 1536 → 1748 → 1824 | 29 → 1 → 0 | 32 / 32 | 37108 / 67244 |
| first fixed record | 3440 → 3660 → 3960 | 0 → 0 → 0 | 2412 → 2632 → 2932 | 26 → 2 → 1 | 176 / 176 | 37152 / 67240 |
| first tiny stack | 2276 → 2292 → 2288 | 0 → 0 → 0 | 1252 → 1268 → 1264 | 37 → 2 → 0 | 0 / 0 | 3740 / 67240 |
| first tiny record | 3316 → 3656 → 3740 | 0 → 0 → 0 | 2288 → 2628 → 2712 | 32 → 6 → 1 | 93 / 93 | 3740 / 67236 |
| first partial stack | 2368 → 2456 → 2440 | 0 → 0 → 0 | 1340 → 1428 → 1412 | 34 → 3 → 2 | 0 / 0 | 37064 / 67244 |
| first partial record | 3628 → 3868 → 3940 | 0 → 0 → 0 | 2600 → 2840 → 2912 | 37 → 2 → 0 | 0 / 0 | 33496 / 67236 |
| first mixed stack | 4456 → 3944 | 0 → 0 | 3428 → 2916 | 50 → 3 | 0 / 0 | 46136 / 67232 |
| first mixed record | 6244 → 6488 | 0 → 0 | 5216 → 5460 | 50 → 2 | 0 / 0 | 36380 / 67236 |
| review fixed record | 3288 → 3608 → 3904 | 0 → 0 → 0 | 2264 → 2584 → 2880 | 23 → 2 → 3 | 288 / 288 | 37096 / 67236 |
| review fixed stack | 2592 → 2616 → 2616 | 0 → 0 → 0 | 1564 → 1588 → 1588 | 29 → 2 → 0 | 0 / 0 | 36828 / 67244 |
| review tiny record | 2996 → 3528 → 3636 | 0 → 0 → 0 | 1968 → 2500 → 2608 | 26 → 9 → 2 | 341 / 341 | 3636 / 67080 |
| review tiny stack | 2276 → 2292 → 2340 | 0 → 0 → 0 | 1248 → 1264 → 1312 | 38 → 1 → 0 | 0 / 0 | 3748 / 67244 |
| review partial record | 3256 → 3656 → 3960 | 0 → 0 → 0 | 2228 → 2628 → 2932 | 29 → 5 → 4 | 379 / 379 | 37176 / 67236 |
| review partial stack | 2400 → 2572 → 2360 | 0 → 0 → 0 | 1372 → 1544 → 1332 | 29 → 1 → 0 | 0 / 0 | 32984 / 67156 |
| review mixed record | 6528 → 6700 | 0 → 0 | 5500 → 5672 | 53 → 0 | 0 / 0 | 40664 / 67184 |
| review mixed stack | 4864 → 6944 | 0 → 2048 | 3836 → 3868 | 52 → 0 | 1594 / 0 | 39856 / 67240 |

CPU covers the server process per checked success. GET p99 is the
worst period p99. Driver CPU and runnable wait cover its active
thread. Mixed uses a fixed duration. Reply totals can differ.

| Order, workload, arm | Replies | Server µs/reply | GET p99 ms | Driver CPU / wait ms |
|---|---:|---:|---:|---:|
| first fixed stack | 144 | 10046.9 | 144.58 | 890 / 132 |
| first fixed record | 144 | 11058.1 | 131.15 | 824 / 181 |
| first tiny stack | 144 | 2305.3 | 35.81 | 81 / 40 |
| first tiny record | 144 | 1291.9 | 23.1 | 65 / 20 |
| first partial stack | 144 | 14701.4 | 36.24 | 394 / 99 |
| first partial record | 144 | 10062.1 | 29.19 | 309 / 119 |
| first mixed stack | 16679 | 872.5 | 82.82 | 5356 / 4574 |
| first mixed record | 16338 | 1032.5 | 100.96 | 6565 / 3339 |
| review fixed record | 144 | 8195.1 | 136.81 | 567 / 208 |
| review fixed stack | 144 | 4910.9 | 98.65 | 206 / 242 |
| review tiny record | 144 | 827.1 | 32.5 | 89 / 21 |
| review tiny stack | 144 | 1513.8 | 20.53 | 46 / 19 |
| review partial record | 144 | 6703.2 | 21.36 | 173 / 172 |
| review partial stack | 144 | 7200.7 | 32.78 | 395 / 194 |
| review mixed record | 17214 | 798.3 | 54.82 | 5216 / 4627 |
| review mixed stack | 14394 | 929.5 | 124.47 | 5595 / 4334 |

## Reproduction

Linux x86-64, WireLab 5da678dc before the patches, src/rattle tree
`aad1db6c189c7d20a996cf32fdf09c51e6330816`. Native Rattle
`3237c1496bb7566637d2bacf51c67d8c984d4e56`. We checked the
recorded Bazel plan with `evidence/check-rattle-plan.py`, confirmed
the changed inputs reached the library and adapter actions and
reused the unchanged component outputs. The fresh library ran
Interface through Typing. All three adapters ran Bodies through
Publish. This relies on the recorded action graph, component cache
and compiler. Compare each binary with its compiler verdict.

For full builds with tools beside the checkout, run these commands
from the repository root. Keep outputs on a failure. The host
denied namespaces here. Only for coordinated exclusive loopback
omit `python tools/netns.py`. Use a separate archive for reversal
with the same binaries and output directory.

```bash
source env.sh
m=bench.soak.rattle.worker_recovery
w=bench/soak/rattle/worker_recovery
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
mkdir -p ../scratch/wire "$out/run"
for arm in stack record hold; do
    mkdir "$out/$arm"
    git archive 5da678dc src/rattle | tar -xC "$out/$arm"
    for change in parked_collect/charged shared_stage/shared idle_return/idle keep_one/guard \
                  active_return/active poll_storage/record; do
        git -C "$out/$arm" apply "$PWD/$w/$change.patch"
    done
    if [ "$arm" != stack ]; then
        git -C "$out/$arm" apply "$PWD/$w/poll_storage/enable.patch"
    fi
    if [ "$arm" = hold ]; then
        git -C "$out/$arm" apply "$PWD/$w/activation/hold.patch"
    fi
    (cd "$out/$arm/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    exe="$out/$arm/src/rattle/bazel-bin/soak"
    cmp "$exe" "$exe.verdict"
done
stack="$out/stack/src/rattle/bazel-bin/soak"
record="$out/record/src/rattle/bazel-bin/soak"
hold="$out/hold/src/rattle/bazel-bin/soak"
run_trial() {
    flock ../scratch/wire/timing.lock taskset -c 2-4 python tools/netns.py python -B -u -m "$@"
}
run_trial "$m.poll_storage.probe" "$stack" "$record" >"$out/run/storage.jsonl"
run_trial "$m.active_return.timers" "$hold" >"$out/run/timers.jsonl"
run_trial "$m.room.eight.refund.parked.capture" Rattle "$stack" >"$out/run/both-credit.jsonl"
run_trial "$m.room.eight.refund.parked.capture" Rattle "$record" >"$out/run/hot-credit.jsonl"
run_trial "$m.active_return.capture" "$stack" "$record" "$hold" "$out/run/first"
run_trial "$m.active_return.capture" "$stack" "$record" "$hold" "$out/run/review" --reverse
python -B -m "$m.poll_storage.replay" "$out/run"
```

Offline checks use Lean 4.19 and the pinned TLC jar.

```bash
source env.sh
m=bench.soak.rattle.worker_recovery
w=bench/soak/rattle/worker_recovery
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
for f in poll_storage/Record active_return/Poll activation/Eligible keep_one/Guard shared_stage/Stage; do
    lean -DwarningAsError=true "$w/$f.lean"
done
python -B -m "$m.active_return.model"
python -B -m "$m.idle_return.model.check"
python -B -m tests.server.shutdown.quiet.model
python -B -m unittest "$m.poll_storage.test_record" "$m.active_return.test_active" \
    "$m.activation.test_activation" "$m.guarded_visits.test_reader" \
    "$m.shared_idle.test_replay" "$m.process_pages.test_pages"
python -B -m "$m.poll_storage.replay"
```
