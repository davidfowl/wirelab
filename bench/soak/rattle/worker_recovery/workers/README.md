# When does each worker see its first request?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) · [Previous control](../pool/#does-the-small-body-miss-require-a-buffer-checkout) · [Native diagnostic](visits.patch) · [Measurement](measure.py) · [Replay](replay.py)

## Can a warmup change the verdict?

**Yes.** Take the ordinary native Rattle build and send 130 credit
queries before three identical waves of empty uploads and short GETs.
In the first pair, both processes started at 1,556 KiB. Look at what
happens to resident memory (RSS) after traffic stops.

| Connections for the 130 queries | Before traffic | After wave 1 | After wave 2 | After wave 3 | Growth from wave 1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2 persistent | 1,712 KiB | 3,988 KiB | 4,884 KiB | 5,024 KiB | **26.0% · miss** |
| 130 fresh | 4,572 KiB | 4,844 KiB | 4,964 KiB | 5,028 KiB | 3.8% · pass |

The passing process ended **4 KiB higher**. More memory was already
resident when the first wave ended. This changes the denominator
and how much growth remains to be measured.

Across [all four pairs](paired/samples.csv), matched by build and
start index, final RSS differed by at most 12 KiB. All four starts
using two connections missed the 10% limit (24.7–26.0%). All four
using fresh connections passed (2.6–4.6%). In the two instrumented
pairs, 3 and 4 workers saw a head before traffic with reuse, compared
with 64 and 60 on fresh connections. Each wave still produced 48
successes and eight expected refusals.

Keep the original cold measurements. Opening extra connections
moves work earlier and changes the bytes exchanged, who closes each
socket and the time spent in setup. It gives no evidence of a memory
saving. We left the server and the acceptance limits unchanged.

## Does first use explain the mixed workload?

**It cannot explain all the growth.** In both instrumented mixed runs,
the same 64 workers had already handled traffic by the end of wave 1.
No new worker handled a head in wave 2. Quiet RSS still rose from
58,484 to 71,384 KiB and from 48,924 to 58,220 KiB. Both ordinary
starts also missed, growing 15.2% and 17.2%.

| Main series | Workers seen before traffic → after wave 1 → after wave 2¹ | Quiet growth across four starts | Growth misses | Peak misses |
| --- | --- | ---: | ---: | ---: |
| Empty uploads | 2 → 46 → 64 | 26.2–33.0% | 4/4 | 0/4 |
| Same uploads after 130 fresh queries | 57 or 62 → 64 → 64 | 2.6–3.4% | 0/4 | 0/4 |
| GETs on new connections | 2 → 64 → 64 | 0–0.8% | 0/4 | 0/4 |
| Mixed traffic | 2 → 64 → 64 | 15.2–22.1% | 4/4 | 3/4 |

¹ Cumulative distinct indices including probes, on the two diagnostic
starts per row. In the empty case, only 36 of the 46 had seen traffic
after wave 1. The [extra worker](../../../../../src/rattle/src/phase.rs#L309-L331)
waits for a full listener with an eligible idle peer. Its counters
stayed at zero across both series.

The main series recorded 75,574 successes and 484 expected refusals.
The paired series added 1,152 and 192 respectively. Across 68 periods
the driver recorded zero reply errors, every steady client made progress
and the slowest measured small GET took 483.27 ms. Each quiet check saw
32 MiB of free upload credit, two sockets and 67 threads. Credit recovery
describes the admission ledger. It cannot establish an RSS bound.

The two mixed waves lasted five seconds each. The driver spent
1.03–1.58 seconds per mixed start runnable but waiting for CPU across
those windows. These are short observations on shared hardware.
They leave sustained progress, allocator behavior and the cost of
different upload sizes on the same active workers open. A useful next
comparison holds request counts and worker identities fixed while
varying the size of live uploads.

## What counts as a visit?

A [graceful listener](../../../../../src/rattle/src/shutdown.rs) with
64 connection slots starts 65 workers. The additional worker can wait
with a connection at capacity. Each worker has a stable index for
the lifetime of this listener. We use one listener per process.

The [diagnostic patch](visits.patch) counts heads that entered the
active phase before resource admission, including uploads refused for
lack of credit. It excludes TCP accepts that never reach that point.
One counter per worker records traffic and a second counts probes.
The latter includes startup and recovery queries, the in-wave check
that all credit was charged, and the snapshot request itself. Only
the diagnostic build returns worker counts. The ordinary adapter
returns the expected query echo on the same route.

[Lean](Seen.lean) shows why per-wave totals are insufficient. One
worker in each of two waves can mean one worker in all, or two. The
[replay](replay.py) compares each worker with its own previous count
and takes the union of worker indices. A worker that served a probe
and a request contributes once to that union. A first traffic visit
can still be a repeat visit when probes are included.

The proof assumes stable indices and nondecreasing counters with no
wrap or reset. The diagnostic scans relaxed atomic counters in index
order, without stopping workers. This is not an atomic snapshot of
the listener. [The socket check](identity.py) uses two persistent
clients and a separate observer. It checks that the original two
connections keep their distinct indices when one switches to a
credit probe and the other sends another ordinary GET.

## How to read the records

Run each workload on fresh processes in ordinary, diagnostic,
diagnostic, ordinary order. Both builds receive the initial health
check, a pre-traffic snapshot and one snapshot in place of the
ordinary settlement query after each wave. Keep the first round.

* **Empty** repeats the [empty chunked upload schedule](../pool/measure.py).
  Each of three waves has eight grants, eight refusals and 20 clients
  checking two short replies each. Expect 56 counted traffic heads,
  48 successes and eight refusals. The in-wave credit check is separate.
* **Primed** adds 130 verified credit queries on fresh sockets before
  the pre-traffic snapshot. The three waves remain identical.
* **Reconnect** opens 320 sockets for 320 checked GETs per wave.
* **Mixed** runs two five-second arrival windows with competing uploads,
  stalled peers and resets. Observed heads may exceed successes plus
  refusals. Neither an incomplete request nor a reset means a handler ran.

The [second series](paired/attempts.csv) compares Primed with **Reuse**.
Both send 130 additional credit queries. Reuse requires two connections
of 65 requests each, below the 100-request limit. Primed asks the server
to close after each query and verifies EOF. Reuse checks that each group
keeps its original socket. The two schedules also differ in connection
teardown, elapsed time and allocator activity.

| Records | Main series | Equal query counts |
| --- | --- | --- |
| Executable hashes, process CPU and misses | [Attempts](attempts.csv) | [Attempts](paired/attempts.csv) |
| Memory, CPU, timing and progress | [Samples](samples.csv) | [Samples](paired/samples.csv) |
| Per-worker traffic and probe counters | [Visits](visits.csv) | [Visits](paired/visits.csv) |

The snapshot at period −1 precedes traffic. Each later snapshot
follows a quiet interval. The driver records RSS after the startup
health check (`empty_kib`), before each wave (`initial_kib`) and
after settlement (`quiet_kib`). The absolute limit stays at startup
plus 64 MiB. Count every observed excess. Growth compares the highest
later quiet sample with the first, with a 10% limit. A small GET over
two seconds fails. The driver and extra peak flag can report the
same excess.

Whole-process server CPU includes startup, setup queries, all traffic,
recovery and shutdown. Its denominator excludes setup queries and
refusals. Active server and client CPU start after setup. Driver-thread
time and runnable wait use Linux schedstat. The client process includes
the [memory observer](../burst/observer.py). That observer samples
during traffic. Kernel high-water readings include setup, but sampling
cannot exclude a missed peak. Setup wall and client CPU are separate.

## Reproduce on Linux

Run the offline checks from the repository root.

```sh
source env.sh
dir=bench/soak/rattle/worker_recovery/workers
pkg=bench.soak.rattle.worker_recovery.workers
lean -DwarningAsError=true "$dir/Seen.lean"
python -B -m unittest "$pkg.test_replay"
python -B -m "$pkg.replay" "$dir"
python -B -m "$pkg.replay" "$dir" --paired
```

For fresh measurements use sibling worktrees next to the pinned tools.
A missed limit makes the live command exit with failure. Keep both
series and replay each independently of its live verdict.

```sh
git worktree add --detach ../workers-base a87a5b5a
git worktree add --detach ../workers-visits a87a5b5a
git -C ../workers-visits apply "$PWD/$dir/visits.patch"
(cd ../workers-base/src/rattle && bazel build --lockfile_mode=error :soak)
(cd ../workers-visits/src/rattle && bazel build --lockfile_mode=error :soak)
base=../workers-base/src/rattle/bazel-bin/soak
visits=../workers-visits/src/rattle/bazel-bin/soak
python -B tools/netns.py python -B -m "$pkg.identity" "$visits"
python -B tools/netns.py python -B -m "$pkg.measure" "$base" "$visits" ../workers-results
python -B tools/netns.py python -B -m "$pkg.measure" "$base" "$visits" ../workers-results/paired --paired
python -B -m "$pkg.replay" ../workers-results
python -B -m "$pkg.replay" ../workers-results --paired
```

Both measured builds used [a87a5b5a](https://github.com/davidfowl/wirelab/commit/a87a5b5a),
the diagnostic with the patch applied. We audited the Bazel graph
and replayed its native actions on memory-backed storage. Eight common
components built once. Each library and adapter built separately with
the pinned compiler and cached standard library. Each binary matched
its compiler verdict. The baseline hash matches the preceding pool
experiment. The runs used loopback on shared Linux with a four-CPU
quota. These are development measurements.
