# Which pages remain when Rattle workers go idle?

Keep the shipping code. The guard missed 6 of 10 starts, shipping
9 of 10. The guard passed both tiny and partial starts and missed
both equal, fixed and mixed starts. The [first](first/) and
[reverse](review/) orders completed 81,965 replies with no traffic
errors. All 56 poll samples succeeded on the first attempt, taking
at most 27.2 ms. Codex `native_build` independently checked the
source and compiler verdicts, ran both reverse orders at 08350e71
and 109fc548 from separate archives and reproduced 15 misses in
replay. Both reviewers used the same binaries and machine.

## Expected behavior before measurement

Local #257 policy on 86f5cf77. After a guest, let a worker try
[one idle return](../idle_return/idle.patch) after 500 ms only
while [another waiter remains counted](../keep_one/guard.patch).
Keep every worker eligible, the ordinary upload path, #276 listener
handover and #297 timeout handling. No barrier in the measured
listener. No changes to the shipping tree.

Use [§640 equal work](../equal_mix/) for both native listeners.
Require the same 2,048 successes per period, eight planned refusals,
credit recovery, ordered reuse, exact upload and response results,
declared close and EOF on reply 100 and two more replies after
reconnect. Keep three cold periods, 10% growth at both later quiet
samples, peak at most startup plus 64 MiB, two-second small GET
limit, per-client progress and clean stop. Compare client scheduling
separately from server CPU and delivery. Require all 64 workers to
serve held callbacks in a separate process.

Expect a smaller quiet footprint with cleanup. Check whether
additional pages on worker stacks could account for later growth
without altering the measured verdicts. Do not use stack-adjusted
readings as a new threshold.

## What the guard actually protects

In [Room::work](../../../../../src/rattle/src/room.rs#L710) a worker
counts itself before waiting. After taking a guest it arms one timer.
An expiry consumes that opportunity even if the reservation fails.
The successful atomic decrement leaves at least one other counted
waiter at that instant. A failed reservation goes back to an indefinite
wait with the count intact. No allocator call inside the retry. No
guarantee the last waiter stays free, the scheduler runs it promptly
or it ever rearms.

[Guard.lean](../keep_one/Guard.lean) proves this accounting for
attempts and returns in one generation. [IdlePool](../idle_return/model/)
checks eventual service under its finite scheduling assumptions.
TLC found 103 distinct unguarded states, 59 guarded and 89 guarded
with skipping. Two timeouts can leave no waiter at arrival without
the guard. Timeout then skip still refutes unconditional cleanup.
The [handover model](../../../../../tests/server/shutdown/handover/rattle/model/)
also reproduced 739 and 411 states and its negative controls. Neither
model proves a bound on Linux scheduling, allocator work or RSS, or
checks their full composition.

[Controls](controls/) use separate processes. One worker skipped
cleanup. Two allowed a single 8 MiB unmap. The held build checked
four expiries and reentry. The ordinary build checked quiet stop,
credit conservation and the shipping upload traces. The measured
build has no callback barrier. Cached runtime components and native
compiler correctness are trusted.

## What a stack measurement can explain

After each ordinary VmRSS, smaps and task-counter sample,
[bands.py](bands.py) reads the blocked poll frame of each of 64
workers. It checks the same frames again after reading present bits
for 65 disjoint 4 KiB pages per worker, the page containing the stack
pointer and 64 below. Each interval must fit a writable private
mapping. Task identities and frame pages stay fixed within a start.
Only the masks, elapsed time, attempt count and matching counters are
saved. The non-polling helper must have zero bytes read.

Linux x86-64 only. These are nearby pages, not whole stacks. They
may include other data. Linux need not charge each present page
exactly once in the reported RSS. The snapshots are sequential.
A wake and return to the same frame could go unnoticed. The extra
observer can change spacing between periods. It runs outside the
active clock. Increased read counts include settlement traffic.

For every later cut compare with period zero. Count additions even
when other pages disappeared. [Bands.lean](Bands.lean) proves that
a miss survives every hypothetical reduction up to four KiB per
added page exactly when the later reading exceeds the integer limit
plus that allowance. [Replay](replay.py) checks the actual inputs
against Lean. Its changes columns give added, lost, added on first
readers and added on returning readers in pages. Remaining additions
are on workers without advancing read counts. This sensitivity check
cannot tell which pages could safely be released.

## Keep the rejected first comparison

[Initial forward](initial/first/) at 08350e71 completed equal work
and the first fixed start. The observer then failed to find all
workers polling. Preserve the incomplete prefix. In the [initial
reverse](initial/review/) shipping mixed period 1 recorded five
traffic errors. The [driver](initial/driver.txt) shows only the
first three, all slow-head deadlines. Its five misses count those
three plus growth and peak. The remaining two messages are unknown.
Strict replay rejects this block. Client scheduling and service time
are confounded in a wall-clock check. Do not attribute this to the
server from this trial alone.

The [regression tests](test_bands.py) require both rejections.
At 109fc548 the diagnostic can attempt the poll snapshot up to four
times with no sleep if a worker is between waits. No new settlement,
RSS read, roster or trial selection by memory value. Both orders
were repeated in separate processes with all original thresholds.

## What the same work cost

Both listeners completed 6,144 checked successes per start. Rates use
active wall time. CPU is server CPU over successful replies. The last
two columns separate driver-thread time on CPU and runnable queue time.
Small GET tails report the worst period. One machine, short windows,
shared host and opposite orders. No speed ranking.

| Order | Build | Quiet KiB | High / limit KiB | Replies/s | CPU µs/reply | p99 / max ms | Driver ms | Queued ms |
|---|---|---|---|---:|---:|---|---:|---:|
| First | Shipping | 31480 → 50948 → 68448 | 68448 / 67228 | 1561 | 784 | 197 / 355 | 2812 | 795 |
| First | Guarded | 3528 → 4208 → 3712 | 44372 / 67232 | 2342 | 560 | 47 / 120 | 1811 | 631 |
| Reverse | Guarded | 3376 → 3560 → 3716 | 44040 / 67236 | 1223 | 1035 | 51 / 188 | 3308 | 1174 |
| Reverse | Shipping | 47160 → 60816 → 74108 | 74108 / 67156 | 1770 | 632 | 80 / 154 | 2436 | 646 |

The guard reduced retained memory by over 90% at the end in both
orders. It still failed both starts. The first would pass a last-only
test. It missed in the middle by 328 KiB with the same 38 readers,
zero anonymous huge pages and just 144 KiB of additional band pages.
Even the generous subtraction leaves 184 KiB. Fixed showed a similar
274 KiB residual with 37 readers. In reverse equal work the final miss
was just 3 KiB with 668 KiB in fresh pages. This last observation
alone cannot separate the causes. The two initial equal comparisons
also missed growth on both builds.

A faster active rate and lower server CPU in the first order both
reversed in the second. In the first mixed pair, guarded served more
(16,611 vs 14,790) but at a lower rate (1,168 vs 1,202/s). Its driver
peak reached 72,840 KiB, sampled high 73,152 KiB against 67,232 KiB.
The 6,476 KiB quiet increase coincided with 6,144 KiB in additional
anonymous huge pages. That is a separate lead from the equal-work
miss. Samplers can miss short peaks.

Reverse mixed also exceeded peak (driver 71,780 and sampled 71,912
against 67,232 KiB) while anonymous huge pages stayed at 2,048 KiB.
Do not target stacks or huge pages alone. Measure which worker
allocations stay live through a second period with an unchanged
reader set, and separate those from blocks retained by the allocator.
The fixed middle miss is a smaller reproducer than mixed traffic.

## Reproduce

Use the [§635 prerequisites, stage and publish functions](../worker_accept/CHECKS.md#reproduction)
and its launcher. Pinned Rattle 3237c149, Lean 4.19, Python 3.12,
pinned TLC, Linux x86-64 with permission to inspect a child via procfs.
From a full checkout, set a new work directory and native output
directory. The shipping executable was reused from [§646](../ordinary_body/).
Both experiments repeated the library Interface, Bodies, Contracts,
Theorem and Typing actions once for the common library, then separate
adapter Bodies, Theorem, Verdict and Publish actions. Same audited
Bazel action graph as the §646 follow-up, SHA-256
`b9acf4fc23ee81d6598e1963011cc611a863cc1ef91f42d78f644be1014afd8e`.
The [source check](source.py) hashes the entire Rattle tree after
each deliberate change. Equivalent full builds follow.

```bash
p=bench.soak.rattle.worker_recovery
m=$p.guarded_residency
w=$PWD/bench/soak/rattle/worker_recovery
python -B -m "$m.source"
out=$(mktemp -d)
mkdir "$out/work" "$out/native"
ln -s "$(realpath ../.tools)" "$out/.tools"
cp "$n/launch" "$out/native/"
n=$out/native
git archive 86f5cf77 src/rattle | tar -xC "$out/work"
publish shipping
stage idle_return/idle
stage keep_one/guard
publish guarded
stage activation/hold
publish hold
(cd "$n" && sha256sum -c "$w/guarded_residency/hashes")
```

Use a dedicated host or serialize fixed ports. This host denied
network namespaces, so the runs used the same lock without the
namespace launcher. Controls exit zero. Both captures and the
bundled replay exit one on measured misses. Run each command
separately and inspect failures. Fresh schedules may differ.

```bash
run_guard() {
    flock ../scratch/wire/timing.lock taskset -c 2-4 python tools/netns.py python -B -m "$@"
}
data=$(mktemp -d)
run_guard "$m.controls" "$n" "$data/controls"
run_guard "$m.capture" "$n" "$data/first"
run_guard "$m.capture" "$n" "$data/review" --reverse
python -B -m "$m.replay" "$data"
python -B -m unittest "$m.test_bands"
python -B -m "$m.replay"
lean -DwarningAsError=true "$w/keep_one/Guard.lean"
python -B -m "$p.idle_return.model.check"
python -B -m tests.server.shutdown.handover.rattle.model.check
```
