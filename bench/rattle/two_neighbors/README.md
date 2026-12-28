# Can one busy room use four of eight workers?

In [#379](../local_probe/), concentrating 100 active clients on a
single Rattle watch put at most three workers in reach. Try a
second adjacent helper with no change to the eight-worker pool.
Expect the extra capacity to help a busy room. Check for extra
wakes and costs when the same active clients are spread out.

A room keeps one dedicated worker. Its other worker can serve one
ready visit from either neighbor. Prefer a ready home set, then
clockwise, then counterclockwise. Local identities stay 0 and 1.
The owner uses identity 2 for the incoming clockwise visit and 3
for the incoming counterclockwise visit. A check earns another
direct home check only on a successful local guest take. Neither a
probe nor a multi-set wait may advertise a spare worker.

Keep every socket in its original registration. Keep its deadlines,
guarded admission, handover, claim expiry and queue bounds. No
shipping changes.

## Did the extra worker help?

Another helper reached the busy watch, but its extra visits did
not translate into a throughput gain. Against the previous build with
one incoming helper, the median paired rate fell 5.7% with demand
concentrated and 13.9% with demand spread. Keep this change out of
the shipping implementation.

Compare reserve [#374](../../scale/rattle_ready_helper/), local
[#379](../local_probe/) and ring on four rooms, each with two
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
a fresh archive of 8f0539d0 and supplied pinned binaries. All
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
| Reserve concentrated | 80,804 / 87,216 | 13.28 / 12.25 | 0.87 / 1.47 | 1.68 / 1.70 | 2,324 / 2,332 |
| Local concentrated | 100,985 / 95,700 | 11.62 / 11.53 | 0.87 / 0.79 | 1.43 / 1.72 | 2,334 / 2,336 |
| Ring concentrated | 93,819 / 95,989 | 11.53 / 11.77 | 1.28 / 1.17 | 1.60 / 1.59 | 2,334 / 2,340 |
| Reserve spread | 96,659 / 124,369 | 12.40 / 11.31 | 1.90 / 1.43 | 1.47 / 1.21 | 2,324 / 2,324 |
| Local spread | 103,437 / 104,820 | 12.16 / 11.82 | 1.31 / 1.97 | 0.97 / 1.49 | 2,332 / 2,340 |
| Ring spread | 78,677 / 114,366 | 13.82 / 11.65 | 1.83 / 1.12 | 2.30 / 1.22 | 2,336 / 2,334 |
| Stock Rattle | 89,495 / 92,965 | 12.67 / 11.97 | 1.39 / 1.22 | 1.78 / 1.63 | 2,036 / 2,036 |
| Hyper | 109,298 / 112,861 | 10.75 / 9.27 | 1.61 / 1.66 | 1.44 / 1.40 | 11,996 / 11,905 |

Compare within a round before taking the median of 16 ratios.
Only throughput and rate wins favor a higher number.

| Ring over control | Rate wins | Rate | CPU/GET | Dispatch p99 | Exchange p99 | End PSS |
|---|---:|---:|---:|---:|---:|---:|
| Concentrated over reserve | 10/16 | 1.1090 | 0.9532 | 1.0301 | 0.9554 | 1.0034 |
| Concentrated over local | 5/16 | 0.9431 | 1.0090 | 1.3247 | 1.0364 | 1.0000 |
| Concentrated over stock | 9/16 | 1.0623 | 0.9310 | 1.2248 | 1.0049 | 1.1475 |
| Concentrated over Hyper | 4/16 | 0.8618 | 1.1335 | 0.6825 | 1.0174 | 0.1956 |
| Spread over reserve | 4/16 | 0.8582 | 1.1791 | 1.0581 | 1.1326 | 1.0034 |
| Spread over local | 7/16 | 0.8610 | 1.0350 | 0.9858 | 1.0136 | 1.0000 |
| Spread over stock | 9/16 | 1.0728 | 1.0464 | 1.4262 | 0.7599 | 1.1473 |
| Spread over Hyper | 5/16 | 0.8318 | 1.2805 | 0.8722 | 1.0097 | 0.1950 |

Order matters. Ring won one of eight spread pairs over local forward
and six in reverse. Its absolute spread median narrowly exceeded
Hyper in reverse but won only three individual pairs. Ring's worst
spread dispatch reached 16.488 ms and its worst exchange 14.034 ms.
Across both orders the client started writes sooner at p99 relative
to Hyper, yet CPU per reply was higher and p99 exchanges were close.
The lower memory sample alone cannot justify this design.

## Where did the extra work go?

[Directional marks](marks.jsonl) come from separate launches with
tracing on, two per row with 4,000 replies. Count a guest when the
owner validates the take. Each visit may serve multiple requests or
none. A borrowed visit never earns a direct home check.

| Build and demand | Clockwise guest / empty | Counterclockwise guest / empty | Home probe guest / empty | Represented wait calls |
|---|---:|---:|---:|---:|
| Local concentrated | 731 / 0 | — | 802 / 11 | 4,695 |
| Ring concentrated | 536 / 0 | 527 / 2 | 615 / 13 | 5,010 |
| Local spread | 102 / 0 | — | 288 / 23 | 4,011 |
| Ring spread | 154 / 0 | 56 / 0 | 291 / 24 | 4,126 |

Concentrated borrowing grew from 731 to 1,063 successful visits.
The extra direction rarely found an empty watch, but some of that
work shifted from the first helper. The number of represented wait
calls increased by 315. An attractive next question is how much
work a helper can safely finish per wake while checking home first.

[Replay](marks.py) counts one call per returned single-set wait or
direct check, two for poll followed by epoll_wait regardless of how
many sets are monitored. The marks can include a wait begun earlier
and omit outstanding calls. Logging perturbs scheduling. An empty
epoll return can follow competing work but cannot identify a lost
wake. The trace cannot establish what caused the rate change.

## Correctness controls and limits

[ring.patch](ring.patch) expands the two Linux pollfd records to
three and supplies the third record in the native Antt obligation.
The owner still checks seat and generation under its own lock.
A borrowed visit uses that owner's tag, handover, slot and return
paths. A promoted waiter stays with its owner. No socket moves.
Home preference holds at the poll snapshot. A new local arrival
can race with lending, and the second neighbor can starve if
another set stays ready. One-set waits at startup or after listener
backoff can still briefly count as free.

The separate [terminal trace](terminal.json) saw 35 borrowed
returns to seats and 45 departures. It checked 512 replies and
final EOFs on 128 clients. All eight directed edges appeared.
[Replay](trial.py) finds a consistent ring assignment because
startup order can differ from numeric epoll descriptor order.
It checks both incoming tags at a common owner and unique observed
owner-token pairs. No local worker trace or continuous observation
of registrations is assumed.

All 14 [admission cases](admission.jsonl) passed. The single-room
worker delay controls at 0, 350 and 10,000 ms exercise the original
claim guard with lending disabled. At four rooms the bursts of 0,
1, 8 and 65 contend for 512 occupied places. At 65 the new build
took 327.943 ms against guard's 389.318 ms. At eight it took
202.715 ms against 163.103 ms. Both met the original one-second
deadline and removed exactly the oldest peers with all 512
remaining connections reusable.

* [Vigil](../../../vigil/models/rattle_neighbors.vigil) checks
  four one-step routing examples, assuming ready guests are taken.
  Six changes violate the expected priorities, identities, spare
  count, credit or availability of the second neighbor.
* [Lean](Neighbors.lean) proves a unique tag at each owner for
  each eligible home and worker, with local worker zero confined
  to home. The low 16 claim bits preserve tag plus one on natural
  numbers. This assumes stable registration order and no overflow.
* [TLC](Neighbors.tla) explores 73 distinct states with two seats,
  four eligible workers, one optional volunteer claim, and atomic
  takes and departures. Keeping a copy of a taken seat, reusing
  tag 2, or letting another worker clear the claim all fail.
  The projection omits new generations, expiry and scheduling.
* [Tests](test_neighbors.py) corrupt identities, remove a direction,
  duplicate a visit, misroute the dedicated worker, issue a probe
  after borrowing and swap a native pin. The original checks and
  counterexamples are unchanged.

These checks do not prove compiled equivalence, fairness, shutdown,
absolute latency or sustained capacity.

## Reproduce

Follow [#379](../local_probe/) through its patch on the same
cf5c3db3 archive. Rattle sources at 35efdae9 have the same tree.
Use a separate directory for the ring build and run the following
after applying all previous patches.

```bash
b=bench/rattle/two_neighbors
m=bench.rattle.two_neighbors
patch --fuzz=0 -p1 -d "$src" < "$b/ring.patch"
(cd "$src/src/rattle" && bazel build --lockfile_mode=error :store)
```

The recorded build replayed the audited Bazel graph a89a22ce with
Rattle 3237c149 and compiler f33002fb. Fresh native actions checked
the library through typing and the store through verdict and publish.
An outer shell returned status 1 after reporting completed actions.
The cause is unresolved. The native log showed successful Publish,
and independent byte comparison and SHA-256 checks confirmed the
publication matched its verdict at 98f2c090.
During integration a second native build in a fresh work directory
replayed the audited actions through Publish with exit 0. Both files
matched each other and the original timed executable byte for byte.
The original shell error remains unexplained. Each capture also
checks binaries before and after. Keep `ring` and `ring.verdict`
in `$BIN` beside the pinned stock, guard, reserve and local builds
and their verdicts. Set `$CLIENT` to the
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
the two-neighbor variant. Admission retains the no-helper guard.

```bash
python -B -m "$m.trial" terminal "$b/terminal.json"
python -B -m "$m.trial" admission "$b/admission.jsonl"
python -B -m "$m.trial" active "$b/forward.jsonl" --with-reverse "$b/reverse.jsonl"
python -B -m "$m.marks" "$b/marks.jsonl"
python -B -m unittest "$m.test_neighbors" bench.rattle.local_probe.test_local bench.rattle.ready_probe.test_probe \
  bench.scale.rattle_ready_helper.test_helper bench.scale.rattle_active_skew.test_skew \
  bench.scale.active.test_active bench.scale.rattle_claim_expiry.test_claim
lean -DwarningAsError=true "$b/Neighbors.lean"
python -B -m "$m.model"
scripts/ci/vigil.sh
```
