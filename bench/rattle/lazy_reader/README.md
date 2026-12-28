# Who pays for the reader after a visit?

[The one-neighbor build](../follow/) discards an empty BufReader at
every handoff. A returning bare socket allocates another 8 KiB reader.
[Keeping 512 bytes for every connection](../../scale/rattle_watches/)
raised idle memory and had mixed large-body results. Try 2 KiB only
when a previous request has been served and a bare socket returns.

Preserve every unread byte on its original socket. Only the small
reader can stay at an empty boundary. Keep the default capacity for
first use and preserve both room and worker handoffs. Expect less
work on frequent reuses at a higher memory floor on previously active
connections. Check both costs and include large bodies. No change to
shipping code, diagnostics, scheduling, admission or timeouts.

The comparison uses the frozen pre-#257 store. The later
[large-message recovery change](https://github.com/davidfowl/wirelab/commit/71e3d405)
is absent from both builds. Its 500 ms rest rule handles blocks
at least 256 KiB. Our 250 ms samples concern live small readers.
Rebuild and rerun both sides before attributing these measurements
to a newer store.

## All connections active

At 1,000 clients the eight-room reader reduced server CPU by 3.3%
and beat #382 in 11 of 12 paired rounds. It retained about 2 MiB
more memory. Both four and eight rooms split their throughput pairs
with Hyper, with median rates within 0.4% and CPU per reply about
4–5% higher. The improvement did not carry through to uneven loads
or large bodies. Keep the default reader and investigate bounded
storage reuse that follows the worker only at empty boundaries.

[Follow](../follow/) is the #382 control. Lazy changes only the
reader policy. Four rooms use two request workers each with one
eligible helper per room. Eight rooms use one worker per room
without borrowing. Each room has its own keeper. Stock has one pool.
Hyper uses four Tokio workers. Client and server share four CPUs.
These are twenty synchronized GET waves per launch, separate from
overnight or separate-host tests. All three-byte replies are checked.

The [all-active driver](../../scale/active/) runs six rotating
positions with 100 and 1,000 active clients in alternating order.
Each cell gives the median of six launches [forward](steady.jsonl)
then six [reverse](steady-reverse.jsonl). Both reversed experiments
use a fresh archive of 46a863ea and supplied pinned binaries.
Dispatch measures wave release to write start. Exchange continues
from there through validation and includes client scheduling and
loopback. CPU measures the server process. End PSS is sampled while
sockets are open. It excludes kernel memory and cannot measure
cumulative allocation or peak usage.

| Clients | Build | GET/s | CPU µs/GET | Dispatch p99 ms | Exchange p99 ms | End PSS KiB |
|---:|---|---:|---:|---:|---:|---:|
| 100 | stock | 136,469 / 101,389 | 9.59 / 10.81 | 0.61 / 1.58 | 0.94 / 1.11 | 1,652 / 1,648 |
| 100 | follow4 | 138,196 / 114,708 | 10.01 / 11.52 | 1.24 / 1.44 | 0.89 / 0.88 | 1,916 / 1,916 |
| 100 | lazy4 | 137,424 / 106,654 | 10.30 / 12.13 | 0.78 / 1.65 | 0.79 / 1.38 | 2,122 / 2,122 |
| 100 | follow8 | 128,579 / 109,264 | 10.11 / 11.13 | 0.77 / 1.62 | 0.80 / 1.09 | 2,082 / 2,080 |
| 100 | lazy8 | 142,834 / 113,714 | 9.68 / 11.55 | 0.71 / 0.92 | 0.83 / 0.87 | 2,294 / 2,294 |
| 100 | Hyper | 148,605 / 118,349 | 7.45 / 9.13 | 0.65 / 0.91 | 0.72 / 1.13 | 2,508 / 2,608 |
| 1,000 | stock | 96,170 / 70,954 | 10.47 / 13.21 | 7.98 / 8.51 | 10.51 / 14.70 | 2,034 / 2,036 |
| 1,000 | follow4 | 143,801 / 117,725 | 10.30 / 10.91 | 7.46 / 12.21 | 7.02 / 11.59 | 2,334 / 2,336 |
| 1,000 | lazy4 | 164,221 / 120,693 | 9.04 / 11.64 | 10.19 / 8.50 | 9.52 / 8.39 | 4,344 / 4,342 |
| 1,000 | follow8 | 156,480 / 110,350 | 10.14 / 12.18 | 7.57 / 12.25 | 6.87 / 12.82 | 2,532 / 2,534 |
| 1,000 | lazy8 | 163,812 / 118,482 | 9.34 / 11.69 | 7.32 / 10.36 | 7.16 / 10.09 | 4,542 / 4,538 |
| 1,000 | Hyper | 154,388 / 124,633 | 8.92 / 10.57 | 11.12 / 11.70 | 9.84 / 10.70 | 15,849 / 15,304 |

For each comparison pair launches from the same round and order
first, then take the median ratio. Higher is better for throughput
and rate wins only. This differs from dividing the medians above.

| Clients | Comparison | Rate wins | Rate | CPU/GET | Dispatch p99 | Exchange p99 | End PSS |
|---:|---|---:|---:|---:|---:|---:|---:|
| 100 | lazy4 / follow4 | 7/12 | 1.0292 | 1.0777 | 0.9960 | 0.8979 | 1.1083 |
| 100 | lazy4 / stock | 6/12 | 1.0135 | 1.1058 | 1.0553 | 0.7863 | 1.2850 |
| 100 | lazy4 / Hyper | 4/12 | 0.8281 | 1.4506 | 1.3821 | 0.9342 | 0.8326 |
| 100 | lazy8 / follow8 | 8/12 | 1.0600 | 0.9813 | 0.8936 | 1.0404 | 1.1043 |
| 100 | lazy8 / stock | 8/12 | 1.0419 | 1.0836 | 1.0568 | 0.8427 | 1.3908 |
| 100 | lazy8 / Hyper | 6/12 | 0.9498 | 1.2989 | 0.9547 | 0.9605 | 0.9019 |
| 1,000 | lazy4 / follow4 | 7/12 | 1.0210 | 1.0119 | 0.7886 | 0.8341 | 1.8587 |
| 1,000 | lazy4 / stock | 12/12 | 1.6968 | 0.8695 | 1.0611 | 0.7656 | 2.1316 |
| 1,000 | lazy4 / Hyper | 6/12 | 0.9980 | 1.0486 | 0.7046 | 0.8336 | 0.2801 |
| 1,000 | lazy8 / follow8 | 11/12 | 1.0594 | 0.9674 | 1.0184 | 1.0156 | 1.7908 |
| 1,000 | lazy8 / stock | 12/12 | 1.6754 | 0.8915 | 1.0604 | 0.7140 | 2.2306 |
| 1,000 | lazy8 / Hyper | 6/12 | 0.9966 | 1.0434 | 0.8031 | 0.8490 | 0.2929 |

All 1,584,000 replies passed. The apparent lead over Hyper at
1,000 in the forward medians reversed in the second order. Both
candidates won four of six pairs against Hyper forward and two of
six in reverse. Four rooms also showed a reversal against follow4,
from 13.7% less CPU to 6.0% more. Eight rooms saved 4.5% then
2.4% against follow8. At 100 clients both used substantially more
CPU than Hyper. These short shared-host measurements cannot
establish a stable ranking or qualify sustained operation.

## Does this help when most connections are quiet?

No consistent advantage. Against [#382](../follow/) on concentrated
demand the median paired rate fell 6.2% while CPU rose 5.7%. With
spread demand the 16 pairs split evenly. Hyper won 12 and 10 pairs
respectively. One [reserve](../../scale/rattle_ready_helper/) spread
wave crossed 100 ms in the forward run. Dispatch reached 116.440 ms
and its largest exchange 79.317 ms. The slowest lazy exchange was
45.830 ms on concentrated demand. Keep the outliers in both comparisons.

[Forward](forward.jsonl) and [independent reverse](reverse.jsonl)
rotate eight arms. The [#373 driver](../../scale/rattle_active_skew/)
warms 1,000 sockets and uses the same 100 through twenty waves.
Select 100 from the densest room or 25 per room. Stock Rattle and
Hyper keep their own schedulers and use the same stride. Actual
indices may vary across processes. Registration maps matched before
and after, which cannot rule out changes in between. All 256,000
timed replies and 128,000 follow-up reuses passed. Numbers below
give medians across eight launches per order.

| Build and demand | GET/s | CPU µs/GET | Dispatch p99 ms | Exchange p99 ms | End PSS KiB |
|---|---:|---:|---:|---:|---:|
| Reserve concentrated | 81,195 / 87,739 | 12.31 / 11.38 | 1.42 / 1.16 | 1.91 / 1.61 | 2,328 / 2,326 |
| Follow concentrated | 99,482 / 90,861 | 11.66 / 12.46 | 1.25 / 1.64 | 1.43 / 1.39 | 2,334 / 2,330 |
| Lazy concentrated | 89,141 / 91,021 | 12.48 / 13.26 | 1.97 / 1.22 | 2.29 / 1.51 | 2,540 / 2,536 |
| Reserve spread | 104,910 / 110,863 | 11.32 / 11.48 | 1.16 / 2.03 | 1.92 / 1.33 | 2,328 / 2,328 |
| Follow spread | 120,633 / 112,312 | 11.58 / 12.18 | 1.53 / 1.13 | 1.26 / 1.17 | 2,336 / 2,336 |
| Lazy spread | 118,570 / 105,446 | 11.19 / 12.58 | 1.17 / 1.25 | 1.22 / 1.14 | 2,548 / 2,548 |
| Stock Rattle | 80,611 / 89,542 | 12.82 / 12.81 | 0.97 / 1.07 | 2.12 / 2.28 | 2,034 / 2,032 |
| Hyper | 121,963 / 125,619 | 9.96 / 9.44 | 1.33 / 0.96 | 1.49 / 1.14 | 11,927 / 11,991 |

| Lazy over control | Rate wins | Rate | CPU/GET | Dispatch p99 | Exchange p99 | End PSS |
|---|---:|---:|---:|---:|---:|---:|
| Concentrated over reserve | 7/16 | 0.9726 | 1.0687 | 1.1500 | 0.9528 | 1.0909 |
| Concentrated over follow | 7/16 | 0.9385 | 1.0566 | 0.9507 | 1.4112 | 1.0875 |
| Concentrated over stock | 10/16 | 1.0919 | 0.9590 | 1.2331 | 1.0414 | 1.2475 |
| Concentrated over Hyper | 4/16 | 0.7728 | 1.2419 | 1.6193 | 1.5454 | 0.2115 |
| Spread over reserve | 11/16 | 1.1016 | 1.0248 | 0.8364 | 0.8719 | 1.0945 |
| Spread over follow | 8/16 | 0.9933 | 1.0100 | 1.0249 | 0.8982 | 1.0924 |
| Spread over stock | 15/16 | 1.2442 | 0.9579 | 1.2259 | 0.4639 | 1.2527 |
| Spread over Hyper | 6/16 | 0.9549 | 1.2117 | 1.1852 | 0.7943 | 0.2127 |

## What does the extra memory buy?

[Separate checks](cost.jsonl) compared the same four-room builds
in both orders on 1,000 sockets. The first warmup serves one GET
per socket. Then 100 remain active in twenty spread waves. Finally
all 1,000 reuse their connections in sequence. Sample PSS after
at least 250 ms quiet at each stage, still holding every socket
open. [Check](cost.py) the live registration map at each sample.
All 8,000 wave replies and 4,000 reuses passed.

| Build | First GET KiB | 100 reused KiB | All reused KiB | Large body CPU ms | Large body wall ms |
|---|---:|---:|---:|---:|---:|
| Follow | 2,336 | 2,336 | 2,336 | 20.629 | 21.933 |
| Lazy | 2,336 | 2,544 | 4,344 | 57.634 | 59.059 |
| Lazy | 2,332 | 2,544 | 4,336 | 8.399 | 9.272 |
| Follow | 2,268 | 2,268 | 2,268 | 7.496 | 8.248 |

Lazy's increases were 208 and 212 KiB after the first 100 repeats
and 2,008 and 2,004 KiB after all 1,000. Follow stayed flat. The
idle increase tracks the number of returning connections. It can
persist after a burst. A 250 ms sample cannot establish a plateau.

The last columns come from **separate processes** in the same
order. After one warm PUT and a 250 ms pause, send a PUT and a
pipelined GET with a 2,200-byte field, checking status, length and
bytes. Include 511, 512, 513, 2,047, 2,048, 2,049 and 8,193-byte
bodies. Split the 2,049-byte body after 1,023 bytes for 250 ms.
Then transfer 1 MiB in each direction eight times. All 124 replies
passed. Large-body CPU and elapsed sums cover those eight transfers
only. The small reader can require more refills. These noisy samples
cannot attribute the difference to specific calls.

## Who owns the bytes?

[The patch](lazy.patch) supplies `Slot::used() > 0` to
`Link::reader`. A bare socket that already served a request gets a
2 KiB BufReader. A buffered socket always keeps its reader on entry.
`Link::new` drops only empty readers whose capacity differs from
2 KiB. This relies on the pinned default being 8 KiB. The branch
applies to uploads on reused connections too. First visits and
direct no-slot calls keep the default. An existing reader holding
the next head can stay large until it returns empty.

The design keeps the connection as the owner. A per-worker cache
would charge fewer slots, but the current BufReader owns its
TcpStream. Returning even a single unread byte to a worker pool
would break request order. Extracting the stream with into_inner
discards the storage. Keeping a placeholder socket in that buffer
would require extra descriptors. The tested design needs neither
a shared pool nor a second descriptor.

* [Lean](Reader.lean) proves when unread bytes force retention and
  bounds requested storage at one reader per charged slot. At 1,024
  empty seats this is at most 2 MiB, or 8 MiB with arbitrary
  read-ahead and 8 KiB large readers. In the ideal empty-return
  sequence over N repeated visits to one bare socket, lazy requests
  2 KiB once instead of N × 8 KiB. That is requested buffer space,
  excluding allocator costs and all other storage. No allocation
  counter was instrumented. The recurrence applies the retention
  rule after each empty handoff. It saves 6 KiB on the first returning
  visit and 8 KiB on each later visit, or 158 KiB for 20 entirely
  separate repeat visits. A wave is not necessarily a new visit.
* [Vigil](../../../vigil/models/rattle_reader.vigil) exercises six
  one-visit scenarios with six deliberate changes. The suffix must
  follow the same socket and the reader cannot change size while
  holding bytes.
* [TLC](Reader.tla) explores 41 states with two workers, two peers
  and two visits each. One peer starts with unread bytes in a large
  reader, the other bare after a prior request. The first return
  retains a byte, the second consumes it. Duplicate ownership,
  swapped suffixes, dropped read-ahead and discarding the short
  reader each fail. This models atomic ownership transitions, with
  no progress or deadline proof.
* [Tests](test_lazy.py) change pins, placement, reply counts, split
  boundaries and sample delays. The models do not prove the compiled
  path always matches the abstraction. The memory samples and wire
  results are separate observations of the native builds.

[Terminal](terminal.json) returned 512 replies and checked EOF on
128 connections, with 24 borrowed reseats and seven departures.
All 14 [admission cases](admission.jsonl) passed. Single-room worker
delays were 0, 350 and 10,000 ms. Four-room bursts of 0, 1, 8 and 65
used the same 512 occupied places and one-second limit. At 65 the
new build finished in 387.092 ms vs 388.573 ms for guard. Each
removed the exact oldest peers and reused 512 remaining sockets.
These checks preserve prior observations and establish no general
wall-time bound.

## Reproduce

Follow [#382](../follow/) through its patch on the same
cf5c3db3 archive. Rattle sources at 0f68f672 have the same tree.
Use a separate directory for the lazy reader build and run the following
after applying all previous patches.

```bash
b=bench/rattle/lazy_reader
m=bench.rattle.lazy_reader
patch --fuzz=0 -p1 -d "$src" < "$b/lazy.patch"
(cd "$src/src/rattle" && bazel build --lockfile_mode=error :store)
```

The recorded build replayed the audited Bazel graph a89a22ce with
Rattle 3237c149 and compiler f33002fb. Fresh native actions checked
the library through typing and the store through verdict and publish.
The native action replay exited successfully. The published binary
and verdict matched byte for byte at digest 59f70b74. Each capture
checks the executable and verdict before and after. Keep `lazy`
and `lazy.verdict` in `$BIN` beside the pinned stock, guard,
reserve and follow builds and their verdicts. Set `$ACTIVE` to the
[all-active driver](../../scale/active/), `$CLIENT` to the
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
taskset -c 0-3 python -B -m "$m.steady" all.jsonl --capture "$BIN" "$ACTIVE" "$HYPER"
taskset -c 0-3 python -B -m "$m.steady" back.jsonl --reverse --capture "$BIN" "$ACTIVE" "$HYPER"
taskset -c 0-3 python -B -m "$m.cost" cost.jsonl --capture "$BIN" "$CLIENT"
```

Replay with the pinned TLC jar in `TLC_JAR`, Lean and Blood on
the path. The skew comparison retains #382 as the matched control. Admission retains the no-helper guard.

```bash
python -B -m "$m.trial" terminal "$b/terminal.json"
python -B -m "$m.trial" admission "$b/admission.jsonl"
python -B -m "$m.trial" active "$b/forward.jsonl" --with-reverse "$b/reverse.jsonl"
python -B -m "$m.steady" "$b/steady.jsonl" --combine "$b/steady-reverse.jsonl"
python -B -m "$m.cost" "$b/cost.jsonl"
python -B -m unittest "$m.test_lazy" bench.rattle.follow.test_follow bench.rattle.two_neighbors.test_neighbors \
  bench.rattle.local_probe.test_local bench.rattle.ready_probe.test_probe \
  bench.scale.rattle_ready_helper.test_helper bench.scale.rattle_active_skew.test_skew \
  bench.scale.active.test_active bench.scale.rattle_claim_expiry.test_claim
lean -DwarningAsError=true "$b/Reader.lean"
python -B -m "$m.model"
python3 -B -m scripts.ci.control_text origin/main
scripts/ci/vigil.sh
```
