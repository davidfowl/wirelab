# Is a second wait useful when the home room stays busy?

In [#374](../../scale/rattle_ready_helper/) a worker can wait for
home or one neighboring room. After every guest visit the eligible
worker polls both sets and tries a nonblocking epoll wait. Multiple
workers may wake and only one can take a given ready guest.

Local policy for this non-shipping comparison. A successful home or
neighbor guest take earns **one** nonblocking home check before the
next dual poll. An empty check, stale token or control event earns
none. A successful probe can earn a new one. Never advertise an
immediate probe as a spare. Keep local priority and the original
owner's generation, slot, guard and absolute deadlines. Keep the
post-listener home wait unchanged. This does not preempt ongoing
visits or guarantee service to a neighbor under steady home demand.

Expect fewer dual polls on busy home rooms and possibly wasted
checks after borrowing from a busy neighbor. Count these separately
outside timed work. Then compare the pinned reserve, the four-room
guard with no borrowing, stock Rattle and Hyper against the new
native store without diagnostic marks. Keep the 1,000 warmed peers,
100 active, 20 waves, 1,024 slots and eight Rattle workers from #373.
Recheck 512-slot admission separately and keep every miss.

## Where the useful checks were

The previous room mattered. In the concentrated case, every one of
725 direct home checks immediately following a neighbor visit came
back empty. After a local take, 646 of 656 checks found a guest.
With clients spread out, the corresponding counts were 12 of 147
and 316 of 345. Trying home after *every* visit wastes calls,
especially on workers lending a hand to the only busy neighbor.

[Separate diagnostic launches](marks.jsonl) ran the same probe build
with home checks off and on. Each row below pools two launches and
4,000 verified GETs. A guest means an owner-validated take. A single
visit can handle multiple requests. Empty means epoll returned zero,
which cannot establish that another worker took the event.

| Workload | Probe | Home-only wait guests | Dual poll, home guests | Dual poll, neighbor guests | Dual then empty | Probe guests | Probe empty |
|---|---|---:|---:|---:|---:|---:|---:|
| Concentrated | Off | 2,861 | 360 | 716 | 1 | 0 | 0 |
| Concentrated | On | 2,569 | 11 | 726 | 3 | 646 | 735 |
| Spread | Off | 3,290 | 397 | 178 | 1 | 0 | 0 |
| Spread | On | 3,368 | 18 | 149 | 1 | 328 | 164 |

With probing off, only one dual poll per workload ended in an
empty epoll check. These traces give little reason to attribute
the CPU gap to empty wakes alone. Each two-set poll adds a syscall
even when it finds work. The trace writes a line for each returned
epoll wait and can change contention. It does not count starts of
waits that never returned in the observation window. No timing from
these launches enters the performance comparison.

[marks.py](marks.py) takes a byte offset in the trace after the first
registration snapshot and another before the second. This excludes
warmup replies and later reuse requests, but can include adjacent
empty returns. Each worker's first mark may refer to an opportunity
earned before the window. We check subsequent direct attempts
against that same worker's preceding guest mark. A marker names the
original target epoll descriptor. It does not identify individual
client writes or the reason a wait ended empty.

## What happened without marks

The [forward](forward.jsonl) and [reverse](reverse.jsonl) runs verified
256,000 timed replies and 128,000 subsequent reuses. No wave crossed
100 ms. The reverse used a separate archive of b10dba26 with the
same pinned native binaries. In each order rotate eight arms through
all positions. Use the [#373](../../scale/rattle_active_skew/) driver,
its verified endpoint maps and the same three-byte stored response.
All processes share four CPUs.

Each cell below shows medians for forward and reverse separately.
Dispatch is client release to write start. Exchange is write start
through validation, including client and loopback costs. CPU is
server process time per checked GET. PSS is resident memory sampled
with the 1,000 clients still connected. It cannot measure allocations
or peak memory.

| Build and demand | GET/s | CPU µs/GET | Dispatch p99 ms | Exchange p99 ms | End PSS KiB |
|---|---:|---:|---:|---:|---:|
| Reserve concentrated | 81,477 / 94,517 | 12.99 / 12.11 | 1.91 / 0.84 | 2.43 / 1.77 | 2,328 / 2,326 |
| Probe concentrated | 96,876 / 89,292 | 11.25 / 12.42 | 1.30 / 1.01 | 1.21 / 1.70 | 2,332 / 2,336 |
| Reserve spread | 107,499 / 104,068 | 12.12 / 12.91 | 1.54 / 1.05 | 1.55 / 1.16 | 2,328 / 2,326 |
| Probe spread | 100,767 / 95,185 | 12.03 / 12.57 | 1.44 / 1.65 | 1.44 / 1.70 | 2,334 / 2,332 |
| Hyper | 104,901 / 102,206 | 10.04 / 10.49 | 1.65 / 0.82 | 2.52 / 1.73 | 11,934 / 11,861 |

Against reserve the concentrated rate won 8/8 forward but only 4/8
reverse. The median of all 16 paired ratios was 1.144× for rate and
0.969× for CPU per GET. Spread won 7/16 at 0.962× rate and 1.002× CPU.
Against Hyper the probe won only 5/16 under each layout. Concentrated
rate reached 0.833× at 1.224× CPU, spread 0.884× at 1.330× CPU.

How much comes from client scheduling? Against reserve, the faster
launch had lower p99 dispatch in 12/16 concentrated and 10/16 spread
pairs. It had lower p99 exchange in 15/16 and 14/16. Against Hyper
the faster launch had lower p99 dispatch in only 8/16 and 7/16, while
server CPU per GET was lower in 14/16 and 13/16. Client dispatch
alone does not explain the ranking. These correlated summaries
cannot partition elapsed time into causal fractions or subtract
one percentile from another.

Keep the existing default. The results support trying a home probe
only after a home take as a separate experiment. They do not show
a stable advantage across workloads, sustained load or release
readiness.

## Implementation checks

[probe.patch](probe.patch) changes only Room::work in the
disposable reserve build. A worker spends the opportunity at its
next poll after any local promotions. A home-only wait during
startup or listener backoff can consume it without probing.
Worker zero remains dedicated to home. Quick checks use timeout
zero and cannot change the spare counter. Room::take still
validates the turn under the owner lock. The owner supplies the
original slot and worker identity. No new lock or queue is needed.

The [terminal capture](terminal.json) had 512 checked replies on
128 sockets, including the final EOF checks. Helpers recorded 19
returns and 30 departures. All 14 [admission cases](admission.jsonl)
passed. With 65 waiters the probe took 430.653 ms and guard took
299.960 ms. They kept the same deadline, exact retired ranks and
512 reuses. The one-room worker-delay checks disable borrowing.

* [Vigil](../../../vigil/models/rattle_probe.vigil) checks a single
  eligible worker decision, including a zero probe timeout and
  simultaneous local and remote readiness. Seven examples hold.
  Five mutations fail on retry, false spare, remote priority,
  skipping the check or a positive timeout. No native timing
  judgment or scheduler guarantee.
* [Probe.tla](Probe.tla) starts with one earned check and one ready
  token in each room. Other workers may consume either before the
  helper can take it. TLC explores 23 distinct states. Retrying an
  empty probe fails after 11 distinct states, advertising a spare
  or skipping the probe after two each. No later arrivals, timers,
  shutdown or fairness. The existing owner-side model in #374 covers
  the generation check.
* [Probe.lean](Probe.lean) bounds quick checks by prior guest takes
  plus at most one initial opportunity. It assumes each transition
  requires a preceding guest or initial credit. It proves the bound
  for arbitrary finite lists, separately from the compiled loop.
* [Tests](test_probe.py) swap builds, change target identity, and
  assign another worker's opportunity. A trace that begins or ends
  between two events cannot settle what happened outside its edges.

## Reproduction

Follow the [#374 build](../../scale/rattle_ready_helper/) through the
reserve patch, using cf5c3db3 with the same Rattle sources as 7517e87f.
Apply the last patch before compiling in a fresh directory.

```bash
b=bench/rattle/ready_probe
m=bench.rattle.ready_probe
patch --fuzz=0 -p1 -d "$src" < "$b/probe.patch"
(cd "$src/src/rattle" && bazel build --lockfile_mode=error :store)
```

This run used Rattle 3237c149, compiler f33002fb and the previously
audited Bazel graph a89a22ce. It replayed native library actions
through typing and store actions through theorem, verdict and publish.
The probe publication and verdict had identical digest 0c1c5cd5.
Keep them as `probe` and `probe.verdict` in `$BIN` beside the pinned
`stock`, `guard`, `reserve` and matching verdicts. Use #373's pinned
driver as `$CLIENT` and Hyper as `$HYPER`. Use fresh destinations on
an isolated Linux loopback. Here a single lock excluded simultaneous
timing and compilation.

```bash
export GOMAXPROCS=4 TOKIO_WORKER_THREADS=4
taskset -c 0-3 python -B -m "$m.trial" terminal terminal.json --capture "$BIN"
taskset -c 0,1 python -B -m "$m.trial" admission admission.jsonl --capture "$BIN"
taskset -c 0-3 python -B -m "$m.trial" active first.jsonl --capture "$BIN" "$CLIENT" "$HYPER"
taskset -c 0-3 python -B -m "$m.trial" active last.jsonl --reverse --capture "$BIN" "$CLIENT" "$HYPER"
taskset -c 0-3 python -B -m "$m.marks" events.jsonl --capture "$BIN" "$CLIENT"
```

Replay the checked-in captures, with the pinned TLC jar in
`TLC_JAR` and Blood and Lean on the path.

```bash
python -B -m "$m.trial" terminal "$b/terminal.json"
python -B -m "$m.trial" admission "$b/admission.jsonl"
python -B -m "$m.trial" active "$b/forward.jsonl" --with-reverse "$b/reverse.jsonl"
python -B -m "$m.marks" "$b/marks.jsonl"
python -B -m unittest "$m.test_probe" bench.scale.rattle_ready_helper.test_helper \
  bench.scale.rattle_active_skew.test_skew bench.scale.active.test_active bench.scale.rattle_claim_expiry.test_claim
lean -DwarningAsError=true "$b/Probe.lean"
python -B -m "$m.model"
scripts/ci/vigil.sh
```
