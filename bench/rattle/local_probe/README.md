# Should the next home check depend on the previous owner?

In the [#375 diagnostic](../ready_probe/) an immediate home check
found work on 646 of 656 attempts after local service and none
of 725 after a neighboring visit under concentrated demand.
For a fresh comparison change just [one condition](local.patch).
Only an owner-validated **local** guest take earns one zero-time
home check. After a neighboring take return to the two-set poll,
with home first if both are ready. An empty check spends the
opportunity. Count neither kind of check as a spare.

Expect fewer empty checks, especially on the worker lending a hand
to a busy neighbor. Measure whether that translates to CPU per GET
and rate for both concentrated and spread demand. Keep the 1,000
warm peers and the same 100 active for twenty waves. Preserve the
eight-worker limit, 1,024 slots, owner registration, deadlines and
[guarded admission](../../scale/rattle_claim_expiry/) checks. No
shipping code changes.

## Fewer empty checks, no clear gain over the earlier probe

The prediction about empty checks held in [diagnostic runs](marks.jsonl)
but the earlier probe still matched or beat the new rule under load.
For spread demand the new rule beat Hyper in six of eight pairs
in each order. It beat the earlier probe in only seven of 16 pairs.
Concentrated throughput still fell short of Hyper.

Reserve is [#374](../../scale/rattle_ready_helper/) with conservative
spare accounting. Probe is [#375](../ready_probe/) after any valid
take. Local is this change. The [forward](forward.jsonl) and
[independent reverse](reverse.jsonl) rotate all eight arms through
every position. The reverse used a fresh archive of 5c3e6a41 and
the supplied, matching native binaries. All 256,000 timed replies
and 128,000 subsequent reuses passed. No wave reached 100 ms.

Each cell gives the median of eight launches forward and then eight
reverse. All processes share four CPUs. The client measures dispatch
from wave release to write start, then exchange through validation.
That includes loopback and further client scheduling. CPU is server
process time per checked reply. End PSS measures resident memory
with all connections still open. It does not reveal cumulative allocation or peak usage.

| Build and demand | GET/s | CPU µs/GET | Dispatch p99 ms | Exchange p99 ms | End PSS KiB |
|---|---:|---:|---:|---:|---:|
| Reserve concentrated | 94,242 / 78,052 | 12.26 / 12.66 | 0.84 / 1.12 | 1.64 / 1.73 | 2,328 / 2,328 |
| Probe concentrated | 81,827 / 84,783 | 13.28 / 11.24 | 1.08 / 1.06 | 2.46 / 2.06 | 2,336 / 2,336 |
| Local concentrated | 70,883 / 86,567 | 13.39 / 12.03 | 1.15 / 1.18 | 3.26 / 1.70 | 2,336 / 2,336 |
| Reserve spread | 91,924 / 109,866 | 12.82 / 12.15 | 1.95 / 1.42 | 1.76 / 1.18 | 2,324 / 2,330 |
| Probe spread | 109,303 / 102,903 | 12.75 / 13.17 | 1.35 / 1.03 | 1.46 / 1.50 | 2,336 / 2,328 |
| Local spread | 109,965 / 107,214 | 12.97 / 12.04 | 1.68 / 1.45 | 1.30 / 1.94 | 2,338 / 2,336 |
| Hyper | 97,318 / 92,274 | 11.30 / 10.97 | 1.58 / 1.67 | 2.17 / 2.38 | 11,886 / 11,922 |

Compare within a round before taking the median of 16 ratios.
Only throughput and rate wins favor a higher number.

| Local over control | Rate wins | Rate | CPU/GET | Dispatch p99 | Exchange p99 | End PSS |
|---|---:|---:|---:|---:|---:|---:|
| Concentrated over reserve | 7/16 | 0.951 | 0.981 | 1.427 | 1.134 | 1.003 |
| Concentrated over probe | 8/16 | 1.048 | 1.042 | 1.051 | 0.850 | 1.000 |
| Concentrated over Hyper | 4/16 | 0.825 | 1.068 | 0.796 | 0.893 | 0.196 |
| Spread over reserve | 10/16 | 1.046 | 0.939 | 1.232 | 0.917 | 1.003 |
| Spread over probe | 7/16 | 0.978 | 1.004 | 1.313 | 1.068 | 1.001 |
| Spread over Hyper | 12/16 | 1.141 | 1.052 | 0.971 | 0.629 | 0.196 |

The spread advantage over pinned Hyper cost 5.2% more CPU per GET.
Against probe, spread CPU changed by less than 1% and throughput
fell 2.2%. Concentrated CPU rose 4.2%. Order mattered. The new
rule reached 0.752× concentrated reserve throughput forward and
1.013× in reverse. The slowest stock dispatch reached 51.8 ms,
and the worst probe exchange reached 45.3 ms. Neither was removed.
These short synchronized waves cannot establish a general server
ranking. Keep this as a diagnostic and leave the default alone.

## What the call counts tell us

[marks.py](marks.py) records both binaries separately with tracing
enabled. Each table row pools two launches and 4,000 checked
replies. A probe hit means the owner validated the guest token
under its lock. It need not correspond to exactly one HTTP reply.

| Build and demand | Probe hits | Empty probes | One-set waits | Two-set waits | Represented wait calls |
|---|---:|---:|---:|---:|---:|
| Probe concentrated | 707 | 355 | 2,872 | 359 | 4,652 |
| Local concentrated | 680 | 12 | 2,501 | 764 | 4,721 |
| Probe spread | 314 | 85 | 3,454 | 93 | 4,039 |
| Local spread | 275 | 31 | 3,430 | 163 | 4,062 |

The earlier build's 349 observed probes immediately after neighboring
work all came back empty when active peers clustered. With demand
spread, 15 found work and 62 returned empty. The local variant had
zero such probes. It can still help a neighbor. In these samples
the incoming helper took 750 concentrated guest visits against 351
before, and 123 spread against 78.

Eliminating an immediate check does not save a syscall if a worker
instead uses poll followed by epoll_wait. Count one call for each
returned direct check or one-set wait, two for each returned dual
path. The represented total went up slightly for both layouts.
These are counts inferred from the code path at each mark. They
omit outstanding waits at the boundary and can include a wait
started earlier. Trace writes change scheduling. They do not prove
an empty return was caused by a competitor, and their timing is
excluded from the performance comparison.

The next question is whether the cost of two waits can be avoided
without changing ownership or using an unreliable spare hint.

## Controls and scope

[local.patch](local.patch) changes only the eligibility expression
in Room::work. A successful take under the owner's seat-generation
check earns a probe only if the helper stayed home. A nonblocking
probe itself can earn another. A home-only wait consumes a pending
opportunity without probing. Startup and listener backoff keep
their old rules. Room::visit, slot construction, claim identity
and promotion remain unchanged. Home wins a simultaneous dual poll.

[Terminal](terminal.json) recorded 35 borrowed returns to a seat
and six departures while checking 512 replies and EOFs on 128
original sockets. All 14 [admission cases](admission.jsonl) passed.
At 65 arrivals the local build took 343.920 ms against guard
333.973 ms. Clients 0–64 departed and all 512 remaining sockets
were reused. The delayed worker cases use one room with borrowing
off and the unchanged expiry and refund checks.

* [Vigil](../../../vigil/models/rattle_local_probe.vigil) checks
  one decision for the dedicated worker or helper. Five examples
  hold and five deliberate mistakes fail, including the #375 rule
  and a simultaneous poll resolved in favor of the neighbor.
* [TLC](LocalProbe.tla) models one eligible helper and one event
  in each set. A competitor can take either event between
  observation and the helper's attempt. Credit plus consumed checks
  must equal successful local takes at every step in this projection.
  TLC reached 24 distinct states. The previous, skipped, stale and
  remote-first controls failed at 14, 5, 12 and 2 states.
  No home-only waits, new arrivals, timers, progress or shutdown
  assumptions are part of this model.
* [Lean](LocalProbe.lean) bounds probes by successful local takes
  plus one potential carry-in. It assumes per-worker traces respect
  credit eligibility and allows a home-only wait to discard one.
  The first automated induction step left two goals open. The
  revised proof makes the count at the head of the list explicit.
  None of these models proves execution time or compiled equivalence.
* [Replay](marks.py) checks both granting and spending on consecutive
  observable events of the same worker. A trace slice can miss an
  event at either boundary. [Controlled changes](test_local.py)
  insert a probe after borrowing, steal a different worker's
  opportunity, assign the wrong target or swap binaries.

## Reproduce

Follow [#375](../ready_probe/) through its patch on the same
cf5c3db3 archive. Rattle sources at e21830ad have the same tree.
Use a separate directory for the local build and run the following
after applying all previous patches.

```bash
b=bench/rattle/local_probe
m=bench.rattle.local_probe
patch --fuzz=0 -p1 -d "$src" < "$b/local.patch"
(cd "$src/src/rattle" && bazel build --lockfile_mode=error :store)
```

The recorded build replayed the audited Bazel graph a89a22ce with
Rattle 3237c149 and compiler f33002fb. Fresh native actions checked
the library through typing and the store through verdict and publish.
The publication and verdict matched at digest 299115b2. Keep them as
`local` and `local.verdict` in `$BIN`, beside the pinned stock, guard,
reserve and probe publications and verdicts. Set `$CLIENT` to the
[#373 driver](../../scale/rattle_active_skew/) and `$HYPER` to the
[pinned comparator](../../scale/hyper/). Use a Linux host with the
required procfs access, isolated loopback and fresh destinations.
On our host one shared lock serialized timings and builds.

```bash
export GOMAXPROCS=4 TOKIO_WORKER_THREADS=4
taskset -c 0-3 python -B -m "$m.trial" terminal terminal.json --capture "$BIN"
taskset -c 0,1 python -B -m "$m.trial" admission admission.jsonl --capture "$BIN"
taskset -c 0-3 python -B -m "$m.trial" active first.jsonl --capture "$BIN" "$CLIENT" "$HYPER"
taskset -c 0-3 python -B -m "$m.trial" active last.jsonl --reverse --capture "$BIN" "$CLIENT" "$HYPER"
taskset -c 0-3 python -B -m "$m.marks" marks.jsonl --capture "$BIN" "$CLIENT"
```

Replay with the pinned TLC jar in `TLC_JAR`, Lean and Blood on
the path. The active runner replaces #375's no-helper arm with
the new local-only variant. Admission retains the no-helper guard.

```bash
python -B -m "$m.trial" terminal "$b/terminal.json"
python -B -m "$m.trial" admission "$b/admission.jsonl"
python -B -m "$m.trial" active "$b/forward.jsonl" --with-reverse "$b/reverse.jsonl"
python -B -m "$m.marks" "$b/marks.jsonl"
python -B -m unittest "$m.test_local" bench.rattle.ready_probe.test_probe \
  bench.scale.rattle_ready_helper.test_helper bench.scale.rattle_active_skew.test_skew \
  bench.scale.active.test_active bench.scale.rattle_claim_expiry.test_claim
lean -DwarningAsError=true "$b/LocalProbe.lean"
python -B -m "$m.model"
scripts/ci/vigil.sh
```
