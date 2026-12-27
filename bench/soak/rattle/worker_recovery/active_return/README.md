# Can the same workers serve successive bursts?

Local #257 policy. Keep 64 workers available to blocked work and
give any worker with a pending return access to the guarded wait.
Gate only entries without a pending return, admitting indices below
busy + 2. Retain all cold growth, peak, credit, response and steady
progress checks. Compare with the same guarded shared stage without
the gate. The barrier variant must admit a full pool before any
handler leaves. Neither candidate changes the installed server.

## What repeated?

**Keep the listener unchanged.** In the [forward comparison](first/work/samples.csv)
the gate passed all four starts. Codex `root` independently
[reversed the builds](review/work/samples.csv) in a separate archive
of 0b348ba6 with the same binaries on this host. The gate then
missed fixed and mixed growth. Both comparisons exited 1.

On fixed uploads, first-period readers fell from 31 to 24 in the
first pair and from 31 to 20 on repeat. Both gated processes
added nine readers later. Their quiet RSS grew by 180 and 284 KiB
respectively. One passed and the other needed another 48 KiB.
The latter finished 408 KiB below its ungated peer. All 284 KiB
of growth also appeared in the unnamed mappings with `nh` advice.
The [reverse snapshots](review/quiet.jsonl) show 1,336 → 1,560
→ 1,620 KiB of private dirty anonymous RSS there while virtual
size **fell** by 2,012 KiB and the region count went from eight
to seven. Other groups stayed flat, including the named main
stack. Neither anonymous huge pages nor swap were observed at
these cuts. From first to last, the nine new readers added
2,295 minor faults, the twenty returning readers 12,998, other
tasks zero. No task added major faults. Fault counts include
transient pages and cannot attribute those 71 resident 4 KiB pages to
worker stacks or allocator storage.

Delaying a worker's first read can make the denominator smaller and the
later increment larger. A count of new readers cannot predict
the increment.

The [blocking controls](first.jsonl) completed in [both orders](review.jsonl).
Connection 62 led the first 64-worker wave, even though request 63
was sent last. The other three waves selected 63. The barrier
checks capacity. It cannot establish arrival order.

The clearest counterexample was reverse mixed. All 53 readers
returned. None was new. Quiet RSS still rose by 824 KiB and
missed by 330 KiB. An additional 2,048 KiB in anonymous huge
pages coincided with a fall of 1,224 KiB in `nh` residency.
Gating first use alone cannot prevent this growth. The next
test should distinguish a guard denial from successful cleanup
that leaves a huge page resident. Track worker-level claims
and successful unmaps in a separate diagnostic build. Keep
the uninstrumented control and unchanged cold limits.

The gated build missed two of eight starts, the control four.
All sampled peaks passed. Peak sampling gaps reached 272.65 ms,
so a short peak could be missed. Across 44 periods there were
45,915 checked successes, 557 refusals, 239 cuts, 4,323 resets
and zero observed reply errors. All quiet checks found the full
32 MiB available, 66 threads and two sockets. The slowest small
GET took 867.61 ms. Every mixed steady client completed at least
161 requests per period.

With the gate, fixed and mixed used less CPU per reply and had
lower GET p99 in both orders. Tiny got worse on both measures.
Partial changed direction. These short runs shared a busy host.
Driver runnable wait also changed substantially. Do not infer
a speedup under deployment load. No sustained run was attempted.

First and returning reader counts below are per period, including
probes. Gap is the largest number of KiB needed to meet the quiet
rule. Residual takes the largest gap after removing only growth
in anonymous huge pages at each corresponding reading.

| Order, workload, arm | Quiet KiB | First readers | Returning | Gap / residual KiB | Peak / limit KiB |
|---|---|---|---|---:|---:|
| first fixed both | 2624 → 2640 → 2820 | 31 → 1 → 1 | 0 → 29 → 27 | 0 / 0 | 41096 / 67220 |
| first fixed hot | 2484 → 2580 → 2664 | 24 → 7 → 2 | 0 → 24 → 26 | 0 / 0 | 37088 / 67240 |
| first tiny both | 2260 → 2360 → 2328 | 37 → 6 → 0 | 0 → 31 → 37 | 0 / 0 | 3736 / 67220 |
| first tiny hot | 2220 → 2260 → 2340 | 25 → 11 → 2 | 0 → 25 → 35 | 0 / 0 | 3708 / 67240 |
| first partial both | 2332 → 2368 → 2428 | 37 → 7 → 0 | 0 → 30 → 38 | 0 / 0 | 35024 / 67220 |
| first partial hot | 2468 → 2280 → 2388 | 33 → 4 → 1 | 0 → 33 → 36 | 0 / 0 | 37056 / 67244 |
| first mixed both | 6168 → 11100 | 57 → 7 | 0 → 55 | 4316 / 220 | 40740 / 67220 |
| first mixed hot | 4676 → 4596 | 52 → 2 | 0 → 52 | 0 / 0 | 42868 / 67240 |
| review fixed hot | 2364 → 2588 → 2648 | 20 → 6 → 3 | 0 → 20 → 26 | 48 / 48 | 33180 / 67244 |
| review fixed both | 2532 → 2924 → 3056 | 31 → 10 → 1 | 0 → 27 → 27 | 271 / 271 | 39360 / 67228 |
| review tiny hot | 2216 → 2260 → 2288 | 28 → 8 → 2 | 0 → 28 → 36 | 0 / 0 | 3760 / 67244 |
| review tiny both | 2292 → 2308 → 4376 | 37 → 2 → 5 | 0 → 35 → 32 | 1855 / 0 | 5792 / 67220 |
| review partial hot | 2340 → 2340 → 2240 | 23 → 8 → 0 | 0 → 23 → 23 | 0 / 0 | 33208 / 67248 |
| review partial both | 2428 → 2436 → 2416 | 37 → 4 → 5 | 0 → 33 → 32 | 0 / 0 | 35044 / 67220 |
| review mixed hot | 4948 → 5772 | 53 → 0 | 0 → 53 | 330 / 0 | 43860 / 67244 |
| review mixed both | 8764 → 12148 | 64 → 0 | 0 → 58 | 2508 / 0 | 56696 / 67216 |

Server CPU covers the process per counted success. GET p99 is the
highest period p99. Driver CPU and runnable wait cover its active
thread. Mixed is duration based, so its reply count can vary.

| Order, workload, arm | Replies | Server µs/reply | GET p99 ms | Driver CPU / wait ms |
|---|---:|---:|---:|---:|
| first fixed both | 144 | 7034.7 | 344.05 | 692 / 469 |
| first fixed hot | 144 | 4364.5 | 78.0 | 251 / 277 |
| first tiny both | 144 | 480.3 | 22.06 | 55 / 5 |
| first tiny hot | 144 | 549.3 | 29.47 | 40 / 13 |
| first partial both | 144 | 3892.7 | 17.2 | 174 / 172 |
| first partial hot | 144 | 4719.9 | 17.79 | 147 / 163 |
| first mixed both | 10735 | 1013.6 | 168.66 | 3888 / 6153 |
| first mixed hot | 13333 | 982.5 | 119.65 | 5344 / 4352 |
| review fixed hot | 144 | 8525.0 | 294.63 | 570 / 355 |
| review fixed both | 144 | 12110.8 | 332.45 | 836 / 301 |
| review tiny hot | 144 | 2306.2 | 43.25 | 223 / 44 |
| review tiny both | 144 | 1354.2 | 26.89 | 65 / 9 |
| review partial hot | 144 | 8593.2 | 16.39 | 336 / 168 |
| review partial both | 144 | 9657.7 | 16.69 | 326 / 204 |
| review mixed hot | 10531 | 1390.3 | 97.2 | 4925 / 5178 |
| review mixed both | 9588 | 1466.1 | 221.16 | 5234 / 4517 |

## Which workers can sleep?

An [earlier gate](../activation/) sometimes cut absolute memory
on fresh GETs, but also cut the baseline used for the growth test.
The [guarded shared stage](../shared_idle/) returned unused pages
and passed the mixed peak check. It still missed quiet growth in
both mixed starts. Putting the gate directly in front of that
cleanup could leave a worker with no opportunity to give pages
back.

The [disposable change](active.patch) uses the same busy count,
index notifications and permanent final wake as the earlier gate.
A non-bell event registers before admission or lookup. A direct
handoff keeps its registration. The worker unregisters before the
next poll, even after a stale event. A guest sets `used`. While
that flag is set, the gate admits the worker regardless of index.
Neither an interrupt nor a stale event clears it. The unchanged
500 ms poll disarms on timeout. If more than one waiter is counted,
the worker can atomically withdraw from that count before cleanup.
It returns to the gate afterward. If only one remains, it stays
counted and retries indefinitely without cleanup or a gate check.

This costs two gate entries per dispatched event and a possible
notification. The gate protects no socket operation. Sleeping
workers do not count toward `free`, so the original reader and
writer patience decisions can change. More than two workers can
still be waiting with zero registered. Eligibility controls entry
only. An already waiting worker can take the next event even
after a colleague finishes.

## What can the checks establish?

* [Poll.lean](Poll.lean) checks entry while pending, the sole index
  opened on increment and the two paths after a timeout. The
  [prefix proof](../activation/Eligible.lean) still applies because
  pending only widens eligibility. Assume distinct indices, no
  overflow or unwinding, a correct ledger, reliable condition
  variable notifications and no notice counter wrap during sleep
  setup. Eligibility does not promise scheduling or an idle CPU.
* [Active.tla](Active.tla) extends the previous gate. TLC explored
  3,080 states with independent returns and 1,593 holding every
  booking until the three-worker pool filled. It checks the ledger,
  the eligibility of sleepers, absence of pending sleepers,
  eventual exit and full booking in the held case. Back may leave
  a flag unchanged for a stale event or arm it for a guest.
  Elapsed allows either guarded outcome. It omits the exact
  availability count and the time taken by cleanup. Assume weak
  fairness of each worker step and final ring, enough events,
  successful calls and eventual handler completion once released.
  Interrupts that immediately retry the same finite poll are
  abstracted away. A separate [guard model](../idle_return/model/)
  starts with two polling workers. It does not verify the whole
  listener with a gate.
* [Controlled changes](model.py) strand a pending worker by
  deleting the bypass, wake one index late, omit the final wake
  and leak a busy registration. Each fails. Even with the bypass,
  a stop can leave a pending bit uncleared at exit. The model
  makes no claim that every timer expires or every cleanup
  succeeds. It omits allocator behavior, code generation and I/O.
* A [separate adapter](../activation/hold.patch) has a synchronous
  barrier of exactly the pool size. Test one and 64 workers in
  both orders. The timed handler lacks this route.
  The barrier requires every worker before the first response.
  The 50 ms check alone cannot show how many were already inside.
  A [four-worker trace](timers.py) pauses for 1.25 s between
  two such waves. Count completed wait returns before sending
  wave two. An expiry does not say whether cleanup won the guard,
  which worker led the barrier or what happens under mixed load.
  The trace adds overhead and does not enter the measurements.

The [four-worker trace](timers.jsonl) contains one 500 ms expiry
per worker before wave two. The first subsequent completed poll
on each worker had an indefinite timeout. All four served again.
At one and four workers the [held-credit control](hot-credit.jsonl)
tested both completion orders for fixed and chunked uploads. Available bytes
stayed at zero through a refused one-byte request and until
one body completed. Both orders restored all 4,259,840 bytes
and drained.

The independent reviewer pointed out a limit. A worker that
expires with `free = 1` clears `used` and stays in an indefinite
poll. Even if another waiter arrives immediately, the first
worker needs another guest to rearm. A listener can pass the
aggregate RSS check while one dormant worker keeps its pages.
Conversely, a count above one does not guarantee that a second
poller will stay ready.

## How to read the cold comparison

Each [start](capture.py) uses the existing [cold plan](../shared_idle/).
No barrier or tracing in the timed processes. The gate is `hot`.
The same collector without it is `both`. Each gets three fixed,
three tiny, three partial and two mixed periods over four processes.
Check 32 MiB credit, ordered replies and small GET progress, a
two-second deadline, peak no higher than startup plus 64 MiB and
quiet RSS no higher than 110% of the first quiet observation.
Keep every later reading, even if a later peak obscures a miss
in the middle.

Task counters are anonymous and cumulative on a stable roster.
Count a first reader on a transition from zero to positive
`rchar` and a returning reader when a positive counter advances.
Include readiness and settlement probes. A worker can awaken
without reading bytes. Totals cannot recover
who touched each page. A [control](test_active.py) transfers one
byte to an unused slot without changing the period total. That
still passes while changing the reader count. A different valid
leader can also pass. This replay trusts the original observations.
Raising only the middle fixed sample from 2,580 to 2,736 KiB
in the first gated start requires a miss even though the last
reading is still within budget. Replay rejects a passing result after that edit.

The [poll proof](../process_pages/quiet.py) assumes one read
of every planned request byte, no other reads of matching length
and the actual fixed-count plans. It says nothing about the mixed
schedule or whether timers actually fired during the cold trials.
The 36 fixed-count periods implied six to seven polls each.
The [growth proof](../shared_idle/Gap.lean) computes the further
saving needed at each sample, also granting a hypothetical
removal of incremental huge pages at that sample. The mappings
follow the RSS reading and are not atomic with it. Neither proof
says a particular worker or allocator caused the growth.

## Reproduction

On Linux x86-64 with native Rattle
`3237c1496bb7566637d2bacf51c67d8c984d4e56`, use WireLab
7780e93a before patching. The input src/rattle tree matches
`da4732ba31fa066cde30adc8c03626357a8a0e5d` for both builds.
Reuse [both](../shared_idle/#reproduction) unchanged. For `hot`,
we checked the source inputs and recorded Bazel plan with
`evidence/check-rattle-plan.py`, then ran native http11 Interface
through Typing and soak Bodies through Publish. For `hold`, we reused
that library and repeated the adapter actions after adding the
handler. This trusts the graph, cached component dependencies,
pinned compiler and build environment. Check each binary byte
for byte against its compiler verdict. Replay pins the archived
digests. New trials require the same binaries across checks and
both orders.

For full builds, start at the repository root with tools beside
the checkout. Run commands individually, preserving output on
failure. This host denied namespace creation. Omit
`tools/netns.py` and its preceding `python` only for coordinated
exclusive loopback. These finite probes use ephemeral ports.

```bash
source env.sh
w=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
mkdir -p ../scratch/wire "$out/run"
for arm in both hot hold; do
    mkdir "$out/$arm"
    git archive 7780e93a src/rattle | tar -xC "$out/$arm"
    for patch in parked_collect/charged shared_stage/shared idle_return/idle keep_one/guard; do
        git -C "$out/$arm" apply "$PWD/$w/$patch.patch"
    done
    if [ "$arm" != both ]; then
        git -C "$out/$arm" apply "$PWD/$w/active_return/active.patch"
    fi
    if [ "$arm" = hold ]; then
        git -C "$out/$arm" apply "$PWD/$w/activation/hold.patch"
    fi
    (cd "$out/$arm/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    exe="$out/$arm/src/rattle/bazel-bin/soak"
    cmp "$exe" "$exe.verdict"
done
run_trial() {
    flock ../scratch/wire/timing.lock taskset -c 2-4 python tools/netns.py python -B -u -m "$@"
}
both="$out/both/src/rattle/bazel-bin/soak"
hot="$out/hot/src/rattle/bazel-bin/soak"
hold="$out/hold/src/rattle/bazel-bin/soak"
run_trial "$m.active_return.timers" "$hold" >"$out/run/timers.jsonl"
run_trial "$m.room.eight.refund.parked.capture" Rattle "$hot" >"$out/run/hot-credit.jsonl"
run_trial "$m.active_return.capture" "$both" "$hot" "$hold" "$out/run/first"
run_trial "$m.active_return.capture" "$both" "$hot" "$hold" "$out/run/review" --reverse
python -B -m "$m.active_return.replay" "$out/run"
```

Offline checks with Lean 4.19 and pinned TLC follow. All 53
tests passed. The independent reviewer reproduced Poll.lean and
both state counts with five expected counterexamples at 2467b319.
Replay exits 1 after reporting all six quiet misses.

```bash
source env.sh
w=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
for f in active_return/Poll activation/Eligible keep_one/Guard shared_stage/Stage; do
    lean -DwarningAsError=true "$w/$f.lean"
done
python -B -m "$m.active_return.model"
python -B -m "$m.activation.model"
python -B -m "$m.idle_return.model.check"
python -B -m unittest "$m.active_return.test_active" "$m.activation.test_activation" \
    "$m.guarded_visits.test_reader" "$m.shared_idle.test_replay" "$m.process_pages.test_pages"
python -B -m "$m.active_return.replay"
```
