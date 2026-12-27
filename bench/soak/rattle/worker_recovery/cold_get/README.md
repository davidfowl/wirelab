# Can cold GETs alone grow the native listener?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) · [Previous one-byte and large bursts](../shared_stage/)

## Expectation before measurement

A short GET has no upload. On the ordinary native Rattle adapter it
must return its exact marker with a length (RFC 9112 §6.3), and a
second request on the same connection must work in order (§9.3).
Preserve the existing 64 workers, 32 MiB credit, 10% quiet growth,
startup plus 64 MiB peak, two-second small request limit and clean
shutdown. Keep all historical misses. A larger first quiet reading
can make the ratio pass even when the listener retains more memory.

Repeat cold starts with three fixed-count periods on the same
executable, switching between the existing 20 × 16 marker GETs on
reused and fresh sockets. Keep the one-byte upload control. Check
how much first use of previously idle threads coincides with new
minor faults and additional resident pages after traffic. Record
server CPU and progress separately from client CPU and scheduling.
Do not warm up the listener, change the allocator or run sustained
load. This diagnostic cannot qualify the release.

A scratch calibration on one new connection saw 36 incoming GET
bytes and one non-main task's Linux `rchar` increase by exactly 36.
Check all bytes per period on the unchanged driver, including
readiness, quiet and settlement probes. Require stable task IDs
and start times during each process, then retain only positions,
counts and mapping totals. Predict 2,052 KiB additional unnamed
`nh` virtual size per first reader as in the
[earlier mapping test](../live_buffer/body_size/workers/maps/).
Expect additional faults from repeat readers even at constant
virtual size. These are diagnostics, never discounts on growth.

## Which starts missed?

**Both kinds of GET missed once.** A collector for large uploads
cannot fix those misses. Keep the current server. Sending more
connections ahead of the measurement could lift the denominator
without saving memory. Reducing workers would change the capacity
test. Neither is a remedy.

The [first series](first.jsonl) exited 1. Codex root independently
repeated the same finite schedule at [3228611f](https://github.com/davidfowl/wirelab/commit/3228611f)
on this host and binary. The [repeat](review.jsonl) exited 0.
Each line below covers one process and three periods. Compare
the highest later quiet RSS to the first quiet reading. Counts
of readers include probes. CPU covers the whole server process
per checked success. Client numbers cover the driving thread's
active CPU and runnable wait over the three bursts. Latency is
the largest period p99 for small GETs.

| Series / work | Quiet KiB | Growth | Readers | CPU µs | p99 ms | Driver CPU / wait ms |
|---|---|---:|---|---:|---:|---:|
| First reuse | 2704 → 2844 → 2856 | 5.6% | 20 → 22 → 22 | 100.1 | 8.83 | 66 / 14 |
| First tiny | 3700 → 3912 → 4120 | **11.4%** | 38 → 40 → 43 | 1412.7 | 28.41 | 89 / 24 |
| First fresh | 3548 → 4344 → 4572 | **28.9%** | 34 → 48 → 52 | 462.6 | 152.24 | 677 / 95 |
| First fresh | 4192 → 4196 → 4200 | 0.2% | 46 → 46 → 46 | 457.4 | 49.02 | 575 / 72 |
| First tiny | 3648 → 3852 → 3992 | 9.4% | 37 → 39 → 40 | 1099.7 | 23.51 | 76 / 18 |
| First reuse | 2772 → 3108 → 3236 | **16.7%** | 21 → 27 → 29 | 201.8 | 29.21 | 99 / 35 |
| Repeat reuse | 2756 → 2880 → 2996 | 8.7% | 21 → 23 → 25 | 171.6 | 13.35 | 74 / 15 |
| Repeat tiny | 3704 → 3788 → 3864 | 4.3% | 38 → 38 → 38 | 1002.2 | 21.78 | 79 / 15 |
| Repeat fresh | 3804 → 4032 → 4092 | 7.6% | 39 → 43 → 44 | 386.0 | 35.73 | 318 / 40 |
| Repeat fresh | 3716 → 4000 → 4004 | 7.8% | 37 → 42 → 42 | 807.2 | 59.63 | 830 / 201 |
| Repeat tiny | 3648 → 3712 → 3992 | 9.4% | 37 → 37 → 41 | 2025.6 | 23.05 | 54 / 11 |
| Repeat reuse | 2760 → 2796 → 2964 | 7.4% | 21 → 21 → 24 | 188.7 | 50.44 | 160 / 30 |

Each GET period used [320 checked markers](../compare.py).
[Tiny](../fixed_length/measure.py) includes 40 GETs, eight one-byte
chunked uploads and eight expected refusals. In 36 periods all
8,256 successes and 96 refusals matched, including per-client
counts. The slowest small GET took 153.27 ms. All quiet samples
had full credit, 66 threads and two sockets. The maximum observed
peak was 4,572 KiB with a minimum allowance of 67,156 KiB. The
longest sampling gap was 127.87 ms. Shared CPUs and only four
starts per workload limit timing comparisons.

## What first use can explain

[Capture](capture.py) reads the child's Linux task counters and
`smaps` immediately after the startup and quiet RSS observations.
One task is the [serving thread](../../../../../src/rattle/checks/soak.rs);
[64 workers](../../../../../src/rattle/src/shutdown.rs) can serve or
[hand over](../../../../../src/rattle/src/room.rs) connections. The
main thread is excluded. Scan time reached 44.3 ms outside the
active periods. The reads are sequential, with no barrier. Startup
VmRSS and the mapping sum differed by as much as 64 KiB.

[Replay](replay.py) sums the increase in task `rchar` across all
non-main tasks. This includes successful bytes from reads, even
on connections subsequently closed. The sums matched the exact
HTTP input including framing and probes in every period. We assume
no other positive reads and stable task identities. A first reader
is a task whose total first becomes positive. This can be a quiet
probe. It does not imply first allocation, exclusive ownership of
a connection or a first handler call.

* Unnamed mappings marked `nh` grew **2,052 KiB virtual** per new
  reader in all 36 intervals. This fits a local heap and a segment
  under the [pinned allocator assumptions](../live_buffer/body_size/workers/maps/#what-linux-can-distinguish).
  The old idle size adjusted for one fewer thread gave a **wrong**
  absolute prediction. Residuals were −2,048 or +4 KiB. The
  [Lean projection](../live_buffer/body_size/workers/maps/Footprint.lean)
  keeps both the signed residual and its changes.
* The same group accounted for all net quiet growth. Its RSS,
  anonymous and private dirty totals coincided. There were no
  anonymous huge pages, swap or observed major faults. The first
  fresh-socket miss gained 1,024 KiB after quiet one. New readers
  incurred 252 minor faults and previous readers four. In the
  reuse miss the split was 110 and six for 464 KiB. In the tiny
  miss it was 66 and 39 for 420 KiB. **A repeat tiny start gained
  160 KiB with no additional readers** and 40 prior-reader faults.
* Counting 4 KiB per non-main minor fault matched the increase in
  this group's RSS from startup at all 18 first-series readings,
  and 15 of 18 in the repeat. The second repeat tiny start added
  only 1,972 KiB for 496 faults, leaving **−12 KiB** at every
  cumulative reading. Later changes from the first quiet reading
  matched in both series. Faults can cover other mappings and
  pages can leave. The scans cannot identify individual pages.
* [Faults.lean](Faults.lean) checks a weaker conditional result.
  If new-reader additions cost at most 4 KiB per counted fault,
  the positive remainder lower-bounds other additions after
  allowing removals. Replay includes all major faults in the
  allowance. The bound assumes aligned observations and complete
  accounting. A zero bound proves no attribution. No change to
  concurrency, credit or ownership is proposed here.

[Tests](test_replay.py) catch an added read byte, a reversed
counter, a missing probe and an erased miss. Offsetting two readers'
byte counts can pass. Removing three recorded faults also passes
generic replay. The historical check rejects this alteration because
it hides the −12 KiB residual. Fresh runs may differ.

A useful next experiment holds reader coverage fixed while varying
only the number of repeat GETs. Compare first and later fault
counts with touched pages in the thread and heap regions separately.
The present totals cannot establish a leak, a live allocation
size or an appropriate release point. Keep the previous large-body
and mixed workload failures and [#9](https://github.com/davidfowl/wirelab/issues/9)
open.

## Repeat on Linux x86-64 with 4 KiB pages

The [ordinary build](../shared_stage/#reproduce-on-linux-x86-64)
and 7e4c0494 have the same Rattle tree
`da4732ba31fa066cde30adc8c03626357a8a0e5d`. Reused native
Rattle 3237c149 executable SHA-256
`381c55a07616e2c84168de3507d9e534f77a713acfbe5017b228dad88a15baf2`
with matching verdict and cached dependencies. No fresh compiler
bootstrap or release validation. No Blood or C# implementation
or comparison changed.

```bash
source env.sh
m=bench.soak.rattle.worker_recovery.cold_get
d=bench/soak/rattle/worker_recovery/cold_get
python -B -m unittest "$m.test_replay"
python -B -m "$m.replay"
python -B -m "$m.replay" "$d/review.jsonl"
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
python tools/netns.py python -B -u -m "$m.capture" src/rattle/bazel-bin/soak > /tmp/cold.jsonl
python -B -m "$m.replay" /tmp/cold.jsonl
```

This host denied network namespaces. We used exclusive ephemeral
loopback under the shared timing lock, pinned to CPUs 2–4. Live
capture returns 1 for a missed limit. Offline replay retains
the result while checking the archive.
