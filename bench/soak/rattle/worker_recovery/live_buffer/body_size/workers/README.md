# Which workers see their first request between quiet samples?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Body size control](../)

The [earlier fixed workload](../) missed the cold 10% growth limit
even with 4 KiB bodies. Does the larger increase from the first quiet
reading to the second coincide with workers handling their first
request? If the increase requires a new worker, it should disappear
when the set of workers stays the same. Count uploads separately.
[Earlier mixed starts](../../../workers/#does-first-use-explain-the-mixed-workload)
grew after all 64 workers had seen requests. Keep those misses.

Use the same three periods, each with three waves of eight uploads,
20 steady GET connections and one control connection. Keep the local
32 MiB admission budget, startup plus 64 MiB peak allowance, progress
checks and original cold denominator. Preserve the full length and
successor checks from RFC 9112 §§6.3 and 9.3. Each upload must have
one echo on its own connection. Each steady worker must handle all
three GETs on its connection. Neither role can exchange workers during
a connection in this listener.

Read counters on the existing quiet connection using `/settle?workers`. Count that
head as well as every credit query and active probe. Do not add a
warmup, new connection or worker barrier. The diagnostic changes
per-head work and the size of the settle response. It cannot identify
which thread owns a page or establish a production memory bound.

## A check for the repeat

In the initial 4 MiB live-release pair, the first quiet readings were
37,120 and 37,224 KiB with 51 and 53 distinct workers. Use the difference
of 52 KiB per additional worker as a simple prediction, fixed before
examining the repeat. For each transition subtract 52 times the count
of newly seen workers from the observed change in quiet KiB. Does this
leave a similar remainder on the independent run? Compare with counting
workers that see an upload for the first time. Neither subtraction changes
the verdict. The two initial observations alone cannot identify the
memory responsible for the difference.

## The larger rise coincided with first use

**Both captures exited 1.** All 12 small-body starts and all four
large-body starts with release after recovery missed the 10% limit.
Each had already crossed it at the second reading. The other eight
large-body starts kept over 36 MiB resident at the first reading.
No sampled peak exceeded startup plus 64 MiB. Keep the server and
limits unchanged.

In every process the number of workers that had handled a request
rose from 45–54 at the first quiet reading to 64 by the second and
stayed there. The [extra worker](../../../../../../../src/rattle/src/phase.rs#L361-L387)
at index 64 recorded no heads. All 24 processes grew again between
readings two and three, by 24 KiB with large bodies and 60–100 KiB
with small ones. That smaller increase required no new worker.
Another 9–18 workers handled their first **upload** during that period.

Each row covers six starts. The first two columns of measurements
show the change between readings one and two. The last two show
the remainder in KiB after applying the [fixed prediction](changes.py)
to each count separately. Negative values mean the prediction was
too high.

| Capture and size | New workers | RSS rise KiB | Remainder by first head | Remainder by first upload |
| --- | ---: | ---: | ---: | ---: |
| [Initial](records/workers.csv), 4 KiB | 10–19 | 616–1,088 | 96–104 | −320 to 152 |
| [Repeat](review/workers.csv), 4 KiB | 10–19 | 612–1,084 | 92–100 | −272 to 148 |
| Initial, 4 MiB | 10–13 | 544–700 | 24 | −340 to −184 |
| Repeat, 4 MiB | 11 | 592–596 | 20–24 | −396 to −236 |

The prediction from [a4513058](https://github.com/davidfowl/wirelab/commit/a4513058)
transferred to the repeat on this host. Five of the six large-body
repeats had exactly the same change at exactly the same worker count.
This is limited variation. No test establishes that each worker uses
52 KiB. The earlier mixed runs still rule out first use as a general
explanation. Next distinguish private resident stack pages from
allocator mappings before and after a worker's first request.

### Could the snapshot itself move RSS?

Yes. The quiet reading followed the counter query. The earlier
`before_settle_kib` reading was 72 KiB lower in every first period
and 8–20 KiB lower thereafter. Comparing those earlier readings also
gave the same 16 first-to-second misses. The interval includes servicing
the query, a possible first visit and other process activity. Counts
include workers used only by probes. No forced collection or coordinated
pause occurred at the quiet reading.

## Work and cost

Both series used the same binary on shared Linux. All 7,776 counted
replies passed. Each of 72 quiet samples reported 32 MiB available,
two sockets and 67 threads. The longest sampling gap was 106.6 ms.
Shorter peaks can escape observation.

| Body | Max sampled KiB | Active server CPU µs per counted reply | Max GET dispatch ms | Max period GET p99 ms | Max client runnable wait ms per period |
| --- | ---: | ---: | ---: | ---: | ---: |
| 4 KiB | 5,268 | 145.3–508.7 | 13.87 | 10.82 | 15.27 |
| 4 MiB | 37,844 | 3,007.0–6,924.6 | 10.27 | 25.74 | 53.18 |

GET dispatch measures scheduling to coroutine entry. The p99 covers
entry to checked reply and is the maximum of 60 GETs per period.
Client runnable wait comes from the driver thread's scheduler counters.
Server process CPU covers all workers, including the active probe.
Only the 108 replies per period from uploads, their successors and
steady GETs enter the denominator. The workloads had 145 and 245
prefix polls and different checksum costs. No speedup is implied.

## What connects the checks to the listener?

The [patch](visits.patch) counts heads after the active phase begins
and before admission or Continue. The [worker loop](../../../../../../../src/rattle/src/shutdown.rs#L247-L285)
keeps one index during the entire drive of a socket. A per-listener
budget holds three cumulative counters per index. The query reads them
in order using relaxed atomic loads. We assume the preceding traffic
is visible by the time its replies are checked and the quiet query
arrives. This is not an atomic snapshot of concurrent traffic.

* [Capture](capture.py) uses the parent traffic and admission checks,
  replacing only the quiet query target. [The identity check](identity.py)
  follows a fixed upload, a chunked upload and echoes on two held sockets.
  A third socket reads the counters. Serving the counters on plain
  `/settle` in the initial build failed the unchanged route check with
  `389 wrong bytes, expected 0`. Using the query string preserved the
  original empty response.
* [Replay](replay.py) checks the parent verdicts, digest, clocks,
  credits, turnover and progress. It reconciles probes with recorded
  polls and count changes with 24 uploads, 24 successors and 60 steady
  GETs per period. The [Lean theorem](Roles.lean) characterizes the
  two possible roles given those assumptions. Replay runs its decision
  on every worker and period. [TLC](model/) shows why combined head
  counts can hide a different set of upload workers.
* Reviewer independent_wave made the quiet query appear one nanosecond
  after traffic or added 100 polls and matching counter increments.
  Both changes passed at 6a5e10f2. [Regression tests](test_workers.py)
  now require the [original quiet loop](../../../../../../../bench/soak/run.py#L260-L269)
  to have time for every 300 ms sleep and at least two seconds in total.
  A consistent reassignment of worker labels can still pass. The
  counters cannot recover the identity of each individual connection.

## Reproduce

Reviewer native_build used the audited Bazel actions with native Rattle
3237c149 on [1779b95c](https://github.com/davidfowl/wirelab/tree/1779b95c).
Apply the [three parent patches](../#how-to-reproduce-it), then
`workers/visits.patch` to a disposable checkout and build the native
`:soak` target. The recorded runs used a fresh library and adapter,
cached standard library and eight unchanged components. The two route
variants shared the library proofs. Each adapter had its own body,
theorem, verdict and publication. Each executable matched its verdict.
The failed route control had SHA-256
`7ca5c1dba24da1541dd1e125dd98a1be767376ee7ce2e1151a085f2e965ff540`.

Reviewer independent_wave repeated [6a5e10f2](https://github.com/davidfowl/wirelab/commit/6a5e10f2)
in a separate checkout with the [same executable](sha256).
No independent compiler bootstrap was attempted. This diagnostic
does not qualify the shipping servers or replace [overnight evidence](https://github.com/davidfowl/wirelab/issues/9).

From the repository root with Lean 4.19, Python 3.12 and the pinned
TLC jar, run the offline checks below.

```sh
source env.sh
p=bench.soak.rattle.worker_recovery
m=$p.live_buffer.body_size.workers
d=bench/soak/rattle/worker_recovery/live_buffer/body_size/workers
python -B -m unittest "$m.test_workers"
python -B -m "$m.model.check"
python -B -m "$p.live_buffer.model.check"
for series in records review; do
    python -B -m "$m.replay" "$d/$series"
    python -B -m "$m.changes" "$d/$series"
done
```

For the bounded diagnostic, set `binary` to the native executable beside
its matching verdict. This host denied network namespaces. We used
exclusive ephemeral ports serially. Retain the exit code even if replay
succeeds on a failure archive.

```sh
out=$(mktemp -d)
digest=$(sha256sum "$binary" | cut -d' ' -f1)
python -B tools/netns.py python -B -m "$p.fixed_length.routes" "$binary"
python -B tools/netns.py python -B -m "$m.identity" "$binary"
status=0
python -B tools/netns.py python -B -m "$m.capture" "$out/run" "$binary" --sha256 "$digest" || status=$?
echo "$status" >"$out/status"
python -B -m "$m.replay" "$out/run" --sha256 "$digest"
```
