# What does a smaller worker pool change after #270?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Listener policy](../../../../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection)

Keep the ordinary [native adapter](../../../../../src/rattle/checks/soak.rs)
and change only its worker argument. Both configurations admit 512
connections. A quiet connection can move between workers after a reply.
No count here assigns sockets to particular threads.

## Expected behavior before measurement

RFC 9112 §§6.3 and 9.3 require complete, self-delimited messages for
reuse. On each of eight sockets, expect 100 Continue, a matching length
and checksum for the upload, then a distinct successful GET on that same
socket. Check 20 independent GETs per wave too. Require zero errors,
refusals and unexpected closes. Keep the two-second small GET limit.

The [driver](../resident/measure.py) waits for all eight grants and a
separate GET confirming zero free credit **before** sending any body.
An unfinished buffered upload still occupies a worker. Compare the
original 64 with nine, the least that can accommodate this ordering.
See the [separate eight-worker schedule](eight/) for the default pool. Keep the 32 MiB charge
even for eight one-byte chunked bodies. Every wave must return all credit.

Use three cold periods of three waves each per process. Keep or replace
upload connections between waves after verified successors. Repeat in
reverse order. Check quiet RSS against 110% of the first quiet reading
and peak against startup plus 64 MiB. Also enforce the [driver's formula](../../../run.py)
at nine workers, startup plus 32 MiB plus 512 KiB per worker. No forced
cleanup or warmup. Mixed and sustained work stays in CI.

## Does the worker count settle recovery?

**No.** In the [first comparison](records/), all eight full-size
starts at 64 workers and seven of eight at nine workers exceeded 10%
quiet growth. [Independent repeat](review/) by independent_wave from a
separate checkout at [0a547710](https://github.com/davidfowl/wirelab/commit/0a547710)
on the same host and binary found eight and six respectively. Two
nine-worker starts passed growth because their first readings were
already high. Both exceeded their own absolute plan.

| Series | Workers | Full starts over 10% | Tiny starts over 10% | Above worker plan | Above startup + 64 MiB | Worst small GET p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 64 | 8/8 | 0/2 | 0/10 | 0/10 | 54.04 |
| First | 9 | 7/8 | 0/2 | 4/10 | 0/10 | 33.05 |
| Repeat | 64 | 8/8 | 2/2 | 0/10 | 0/10 | 60.19 |
| Repeat | 9 | 6/8 | 0/2 | 4/10 | 0/10 | 42.96 |

All 12,960 counted replies passed. All 360 waves returned 32 MiB.
For the repeat's first rotating fixed-body pair, reducing the pool
took peak RSS from 46,164 to 43,560 KiB. The latter already held
40,480 KiB at the first quiet check against a 38,468 KiB ceiling.
Server CPU rose from 5,252 to 6,701 µs per counted reply.
The driver accumulated 118 and 323 ms of runnable wait respectively.
The later pair reversed the latency result. A compiler ran alongside
part of the repeat. Neither series supports a speed claim.

One-byte chunked uploads reserve the same credit but end with much
lower RSS. Even those exceeded quiet growth twice in the repeat.
Closing and reopening upload sockets changes neither the charge nor
the number of messages. It can change which workers receive them.
The records cannot distinguish allocator retention from live data.

## What the checks cover

In [shutdown.rs](../../../../../src/rattle/src/shutdown.rs) the graceful
listener runs one synchronous `Worker::serve` per active worker.
[Buffered collection](../../../../../src/rattle/src/lib.rs) calls
`collect_into` before handing the socket back to
[Room::work](../../../../../src/rattle/src/room.rs).
[Headroom.lean](Headroom.lean) proves that assigning distinct workers
to all live grants and the separate probe is possible exactly when
workers exceed grants. Replay checks 8, 9 and 64 workers against the
driver's slot count. This assumes every granted upload stays active
until the probe. Assignment alone cannot guarantee timely dispatch.

The [room model](../../../../../tla/Room.tla) treats service as a step.
With three connections, two workers and one send each, TLC checked
26,486 distinct states for safety at capacity two and 14,005 for
progress at capacity one under weak fairness of the keeper and each
worker. Removing the turn check or closing unread data violated the
rules. Arming first or forgetting the listener broke progress.
The model omits body waits, allocator behavior and OS scheduling.

## Reproduce

The [recorded executable](sha256) is from
[f27b9441](https://github.com/davidfowl/wirelab/commit/f27b9441).
Reviewer native_build checked the offline Bazel graph and executed
its native library and adapter actions with Rattle 3237c149, cached
standard library and eight unchanged dependencies. The executable
matched its verdict. A clean bootstrap remains under #11.

From the repository root with the pinned tools on PATH, use the
[build instructions](../../../../../src/rattle/README.md) for
`//:soak`. Run the capture only for a short fixed-count comparison.
The 15-second watchdog never selects how many requests to send.

```sh
p=bench.soak.rattle.worker_recovery.room
r=bench/soak/rattle/worker_recovery/room
python -B -m "$p.replay" "$r/records" --lean
python -B -m unittest "$p.test_replay"
python -B tla/check-room.py
python tools/netns.py python -B -m "$p.measure" src/rattle/bazel-bin/soak /tmp/room-results
python -B -m "$p.replay" /tmp/room-results --lean
```

Linux denied network namespace creation here. The captures ran serially
on ephemeral loopback ports. Supply `--sha256` to replay a separately
verified build with a different digest. Capture exits 1 on missed limits.
Replay checks the record and can succeed with recorded misses.

## Compare the allocation change

The [tracked experimental patch](../allocation/bounded/growth.patch)
uses the charged length on first data for fixed bodies and caps
geometric growth at the charge for chunked bodies. It leaves the
one-byte control incremental. The [Lean model](../allocation/bounded/Growth.lean)
checks requested chunk capacity and content given decoded slices that
fit, successful exact reservation and arithmetic within range. The
ordinary [caller](../../../../../src/rattle/src/lib.rs) reserves the
fixed size or chunked limit before Continue. The experiment passes
that charge into the collector. The proof omits transient copies,
the allocator and the decoder. This run has no vector counters.

In a separate checkout of f27b9441, apply only that patch and build
the same native target. Reviewer native_build verified the two changed
files by reversing the patch in a second copy, checked the action graph
and matched the [candidate](bounded.sha256) to its own verdict. Both
executables passed the route and shutdown preflight.

```sh
# Set candidate to the second checkout's absolute bazel-bin/soak path.
python tools/netns.py python -B -m "$p.measure" src/rattle/bazel-bin/soak /tmp/room-pairs --bounded "$candidate"
python -B -m "$p.replay" "$r/review" --lean
python -B -m "$p.replay" "$r/matched" --bounded "$(cat "$r/bounded.sha256")" --lean
lean -DwarningAsError=true "$r/../allocation/bounded/Growth.lean"
```

[Paired starts](matched/) change binary order on the second visit to
each workload and worker count. Count 324 checked replies per process.
Server CPU includes control probes, startup, quiet waits and shutdown.
Client driver CPU and runnable wait cover the active windows alone.
GET p99 is the maximum of 60 timings per period. Timing starts on
coroutine entry. It omits work waiting to be scheduled before entry.

At 0a547710 independent_wave could remove all but one nanosecond of
quiet time, fit an extra nanosecond of wave time outside the sampler,
report excessive driver time or shrink virtual memory below resident
memory. The [replay](replay.py) now rejects each edit. It cannot tell
a plausible change in waiting time from a true reading, assign delay to
one client or see every transient peak. The thread count includes the
adapter main and the listener monitor in addition to configured workers.

### Should the capped collector ship?

**Keep it experimental.** It lowered both sampled peak and final quiet
RSS in all eight fixed-length pairs and six of eight chunked pairs.
Four fixed-length starts at nine workers passed every check with the
patch. At that same worker count one chunked start reached 45,244 KiB.
Across full-size starts, eight of 16 still missed cold growth. Server
CPU rose in three of eight fixed and three of eight chunked pairs.
It also rose in one tiny pair. Small GET p99 comparisons changed
direction between repeats for the same framing and worker count.

Each cell gives ordinary / bounded results. For each full workload
there are four starts per build, two keeping and two rotating upload
connections. The one-byte control has two starts per build, both
keeping connections. CPU divides total server microseconds by counted
successes. Driver wait sums runnable time across active periods.

| Workers | Upload | Growth misses | Peak misses | Highest KiB | CPU µs/reply | Worst GET p99 ms | Driver wait ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 64 | Fixed | 4 / 2 | 0 / 0 | 48,416 / 36,544 | 5,365 / 4,981 | 46.77 / 25.95 | 220 / 361 |
| 64 | Chunked | 4 / 4 | 0 / 0 | 53,348 / 45,948 | 4,756 / 5,404 | 28.53 / 20.15 | 227 / 585 |
| 64 | One byte | 0 / 0 | 0 / 0 | 3,224 / 3,224 | 924 / 567 | 13.91 / 8.05 | 48 / 26 |
| 9 | Fixed | 3 / 0 | 3 / 0 | 45,612 / 34,332 | 4,084 / 4,714 | 23.19 / 26.91 | 429 / 394 |
| 9 | Chunked | 3 / 2 | 4 / 1 | 39,596 / 45,244 | 5,383 / 4,277 | 17.37 / 16.60 | 554 / 657 |
| 9 | One byte | 0 / 0 | 0 / 0 | 1,536 / 1,540 | 225 / 251 | 2.70 / 4.06 | 2 / 9 |

All 12,960 replies passed and all 360 waves recovered credit.
Each of the three captures exited 1. No sampled peak exceeded
startup plus 64 MiB. The largest gap between samples across all
captures was 233.1 ms rounded up. Builds shared the machine during
part of the comparison. These short runs do not qualify sustained
traffic or settle #291. Next measure the default eight workers with
a driver that can finish sending bodies without a ninth worker.
Preserve this stronger simultaneous credit observation separately.
