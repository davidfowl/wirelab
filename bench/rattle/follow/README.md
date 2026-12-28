# Can one helper finish two borrowed visits per turn?

[The second helper](../two_neighbors/) increased represented wait
calls. Use [#379](../local_probe/) with one neighbor. A successful
borrowed guest visit earns exactly one zero-time check of that
same owner's set. Spend it before checking, even on empty or stale
returns. Never earn another from that check. This can save a poll
when the neighbor stays busy. With little work it can cost an extra
epoll_wait.

Home wins simultaneous readiness on every full poll. Between
those polls a helper may perform one extra remote check without
observing new home readiness. At most two borrowed attempts can
precede the next home check. This limits visits, not time or the
number of pipelined requests. Retain a dedicated home worker, the
owner's generation check and deadline, terminal and promotion
rules, and conservative spare accounting. Keep admission and
active checks unchanged. This is a disposable native experiment.

## Did the extra check help?

On a busy watch the extra check improved throughput by 23% against
[#379](../local_probe/) at the median of paired launches. Server
CPU per reply fell 13% and exchange p99 fell 31% even as the client
took 25% longer at p99 to start writes. Spread demand split its
pairs evenly. Hyper still led both workloads. This is a candidate
for further concentration tests, with no shipping change.

Compare reserve [#374](../../scale/rattle_ready_helper/), local
[#379](../local_probe/) and follow on four rooms, each with two
workers, a keeper and 256 slots. Stock has one pool. Pinned Hyper
uses four Tokio threads. The [#373 driver](../../scale/rattle_active_skew/)
warms 1,000 connections then repeats twenty synchronized GET waves on
the same 100 clients. Select 100 from the densest watch for
concentration or 25 per watch for spread. Stock and Hyper use the
same index stride with no partition. This deliberately constructs
skew. Individual indices and socket ages can differ across fresh
launches. Matching registration snapshots before and after the
waves cannot rule out temporary changes in between.

The [forward](forward.jsonl) and [independent reverse](reverse.jsonl)
rotate all eight arms through every position. The reverse used
a fresh archive of f7f55c66 and supplied pinned binaries. All
256,000 timed replies and 128,000 subsequent reuses passed. No wave
reached 100 ms.

Each cell gives the median of eight launches forward and then eight
reverse. All processes share four CPUs. Dispatch runs from wave
release to write start. Exchange runs from there through reply
validation and includes loopback and further client scheduling.
CPU measures server process time per checked reply. End PSS is a
sample with all connections open and does not measure peak memory.

| Build and demand | GET/s | CPU µs/GET | Dispatch p99 ms | Exchange p99 ms | End PSS KiB |
|---|---:|---:|---:|---:|---:|
| Reserve concentrated | 82,773 / 81,843 | 12.39 / 13.58 | 1.07 / 0.88 | 1.82 / 1.76 | 2,328 / 2,328 |
| Local concentrated | 80,063 / 75,400 | 13.39 / 13.94 | 1.53 / 1.00 | 2.36 / 2.38 | 2,336 / 2,330 |
| Follow concentrated | 95,768 / 92,920 | 12.25 / 11.34 | 1.15 / 1.37 | 1.97 / 1.48 | 2,334 / 2,330 |
| Reserve spread | 106,616 / 96,991 | 12.41 / 14.14 | 1.38 / 1.06 | 1.12 / 1.55 | 2,326 / 2,322 |
| Local spread | 93,672 / 78,167 | 12.00 / 14.73 | 1.60 / 1.78 | 2.00 / 1.95 | 2,330 / 2,332 |
| Follow spread | 93,968 / 92,663 | 12.70 / 13.86 | 1.42 / 1.42 | 1.96 / 1.63 | 2,336 / 2,330 |
| Stock Rattle | 77,658 / 74,943 | 13.96 / 13.55 | 1.08 / 1.08 | 3.15 / 2.19 | 2,038 / 2,040 |
| Hyper | 118,136 / 100,165 | 10.14 / 10.77 | 2.13 / 1.45 | 1.77 / 2.07 | 11,889 / 11,901 |

Compare within a round before taking the median of 16 ratios.
Only throughput and rate wins favor a higher number.

| Follow over control | Rate wins | Rate | CPU/GET | Dispatch p99 | Exchange p99 | End PSS |
|---|---:|---:|---:|---:|---:|---:|
| Concentrated over reserve | 11/16 | 1.0508 | 0.9020 | 1.1193 | 0.9652 | 1.0017 |
| Concentrated over local | 11/16 | 1.2295 | 0.8690 | 1.2524 | 0.6886 | 0.9983 |
| Concentrated over stock | 10/16 | 1.1667 | 0.8807 | 1.1265 | 0.6187 | 1.1452 |
| Concentrated over Hyper | 6/16 | 0.8854 | 1.0964 | 0.8801 | 0.8828 | 0.1962 |
| Spread over reserve | 8/16 | 0.9695 | 0.9953 | 1.0839 | 1.1895 | 1.0052 |
| Spread over local | 8/16 | 0.9851 | 0.9695 | 0.9316 | 0.7924 | 1.0000 |
| Spread over stock | 11/16 | 1.2989 | 0.9980 | 1.0827 | 0.5573 | 1.1452 |
| Spread over Hyper | 7/16 | 0.8879 | 1.2323 | 0.7880 | 0.8732 | 0.1959 |

Follow beat local in five concentrated rounds forward and six in
reverse. Against Hyper the median paired ratio changed from 0.834
to 1.027, while both absolute medians remained lower. The slowest
exchange for this build reached 27.238 ms in the forward concentrated
order and 5.738 ms in reverse. PSS samples were close to those of
other helper builds. They show neither cumulative allocation nor
peak usage.

The 23% change is specific to this matched run. Local concentrated
throughput was 100,985 and 95,700 GET/s in the earlier
[#380 comparison](../two_neighbors/), higher than either local
median here. Synchronized waves on a shared host can magnify a
single slow dispatch or service. The difference between runs is a
reason to require a separate-host comparison before extrapolating.

## Did a second check avoid a poll?

[Directional marks](marks.jsonl) come from separate launches with
tracing on, two per row with 4,000 replies. Count a guest when the
owner validates the take. Each visit may serve multiple requests or
none. The follow-up never earns a new check.

| Build and demand | First borrowed guest / empty | Follow-up guest / empty | Home probe guest / empty | Represented wait calls |
|---|---:|---:|---:|---:|
| Local concentrated | 636 / 2 | — | 632 / 11 | 4,602 |
| Follow concentrated | 289 / 0 | 283 / 4 | 501 / 10 | 4,250 |
| Local spread | 64 / 0 | — | 321 / 22 | 3,966 |
| Follow spread | 55 / 0 | 49 / 6 | 284 / 25 | 3,977 |

The concentrated helper found another guest on 283 of 287 extra
checks. For that fixed sequence of successful visits, starting a
new dual poll for each hit would take one more call per hit. Each
miss costs one call. This arithmetic suggests 279 calls avoided in
that window. Recorded totals across all workers fell by 352. On
spread traffic the same arithmetic suggests 43 calls avoided, yet
the observed total grew by 11. The worker mix changed and the
trace window can cut a turn in half. In particular there are two more
first takes than follow-ups on the concentrated traces.
The calculation models local call counts. It cannot predict net CPU.

[Replay](marks.py) counts one call per returned single-set wait or
direct check, two for poll followed by epoll_wait regardless of how
many sets are monitored. The marks can include a wait begun earlier
and omit outstanding calls. Logging perturbs scheduling. An empty
epoll return can follow competing work but cannot identify a lost
wake. The trace cannot establish what caused the rate change.

## How far can a helper leave home?

In [Room::work](follow.patch), the first borrowed visit goes through
the original owner-side take and visit, including its generation
check and owner worker identity 2. Before the next dispatch,
`std::mem::take` consumes the new `again` flag. Only a completed
first borrowed guest earns it. A second attempt stays on the
same epoll descriptor with timeout zero. Empty, stale, bell and
listener paths carry no credit. An extra visit may serve many
requests. One-set waits during startup or listener backoff can still
advertise temporary spare capacity. Local probes can remain pending
through promoted work. This extra borrowed check can delay a newly
ready home guest by a visit, even though worker zero stays local.

[Terminal evidence](terminal.json) covers 512 replies, final EOFs
on 128 clients, six borrowed reseats and 39 borrowed departures.
[Admission](admission.jsonl) passed all 14 original cases. The
one-room worker delay controls at 0, 350 and 10,000 ms disable
lending. With four rooms and all 512 slots occupied, bursts of
0, 1, 8 and 65 kept the original checks. Follow took 183.958 ms for
eight and 339.536 ms for 65, against guard's 204.790 and 358.910 ms.
Both builds removed exactly the oldest peers and reused all 512
remaining connections within the tested protocol. One launch per
case establishes no general timing bound.

* [Vigil](../../../vigil/models/rattle_follow.vigil) checks five
  one-turn examples and seven deliberate changes including
  blocking, chaining and taking an extra visit after stale readiness.
  The marks describe decisions without modeling service time.
* [TLC](Follow.tla) explores 25 distinct states with one dual poll,
  two remote guests, a competitor that can consume either or both,
  and a possible home arrival at any step. A chain, lending after
  a lost take, and ignoring simultaneous home readiness all violate
  the invariant. Returning to home selection ends the turn.
* [Lean](Follow.lean) proves the follow-up cannot renew itself,
  and accounts for represented calls over any list of complete
  turns assuming the second take requires the first.
* [Tests](test_follow.py) change the owner, worker, credit, cost
  or pin. [Trace replay](marks.py) checks the previous returned
  event of that worker, including eligibility and consumption.
  It cannot verify the timeout or credit outside the window.

The models cover no shutdown progress or scheduling guarantee.
The native proof checks and separate replay do not establish that
the compiled binary refines these models.

## Reproduce

Follow [#379](../local_probe/) through its patch on the same
cf5c3db3 archive. Rattle sources at 93964f8f have the same tree.
Use a separate directory for the follow build and run the following
after applying all previous patches.

```bash
b=bench/rattle/follow
m=bench.rattle.follow
patch --fuzz=0 -p1 -d "$src" < "$b/follow.patch"
(cd "$src/src/rattle" && bazel build --lockfile_mode=error :store)
```

The recorded build replayed the audited Bazel graph a89a22ce with
Rattle 3237c149 and compiler f33002fb. Fresh native actions checked
the library through typing and the store through verdict and publish.
The native action replay exited successfully. The published binary
and verdict matched byte for byte at digest 47644b59. Each capture
checks the executable and verdict before and after. Keep `follow`
and `follow.verdict` in `$BIN` beside the pinned stock, guard,
reserve and local builds and their verdicts. Set `$CLIENT` to the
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
the path. The active runner replaces #379's probe arm with
the one-follow-up variant. Admission retains the no-helper guard.

```bash
python -B -m "$m.trial" terminal "$b/terminal.json"
python -B -m "$m.trial" admission "$b/admission.jsonl"
python -B -m "$m.trial" active "$b/forward.jsonl" --with-reverse "$b/reverse.jsonl"
python -B -m "$m.marks" "$b/marks.jsonl"
python -B -m unittest "$m.test_follow" bench.rattle.two_neighbors.test_neighbors bench.rattle.local_probe.test_local bench.rattle.ready_probe.test_probe \
  bench.scale.rattle_ready_helper.test_helper bench.scale.rattle_active_skew.test_skew \
  bench.scale.active.test_active bench.scale.rattle_claim_expiry.test_claim
lean -DwarningAsError=true "$b/Follow.lean"
python -B -m "$m.model"
python3 -B -m scripts.ci.control_text origin/main
scripts/ci/vigil.sh
```
