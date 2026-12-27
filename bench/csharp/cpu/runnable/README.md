# Whose threads are waiting to run?

[Server CPU](../) · [Streaming latency](../../threadpool/latency/reuse/queued/) ·
[CPU target #295](https://github.com/davidfowl/wirelab/issues/295)

**Server CPU fell while latency rose.** With a three-byte streaming
reply, moving from one to four senders reduced server CPU per GET in
every round. Both four-sender runs also delivered more GETs per second,
had higher p99 latency and accumulated more client runnable wait per GET.
The server binary and its runtime settings stayed fixed.

The [matched streaming measurements](tail/) follow the same slow GETs
through both processes. In 34 of 36 windows, more than half of their
combined time elapsed before the server observed the first read.

## Keep the connections and change the load

A [checked Go client](build.py) rotates through 1,000 persistent connections.
Only the number of senders changes. Each sender waits for a complete
reply before sending another request. Four senders can put at most four
requests in flight. They change the offered load and how much real time
the server has to warm up.

In each of [six rounds](windows.jsonl), launch the server once with one
sender and twice with four. Use all six orderings. Each launch warms up
with 12,000 GETs, measures three consecutive windows of 20,000 on the
same sockets and checks all 1,000 again. The client verifies the status,
length and body. The server checks completed exchanges and clean drain.
All 1,080,000 timed GETs passed with zero replacement connections.

| Metric | Four minus one | Range across rounds | Both four-sender runs agreed on direction |
|---|---:|---:|---:|
| GET/s | +9,476 | +3,063 to +10,277 | 6/6 |
| Client p99 µs | +908 | +215 to +1,275 | 6/6 |
| Server CPU µs/GET | −35.16 | −64.35 to −24.63 | 6/6 |
| Server runnable wait µs/GET | −14.47 | −33.94 to +0.74 | 5/6 |
| Client CPU µs/GET | −11.87 | −36.15 to +2.30 | 4/6 |
| Client runnable wait µs/GET | +15.48 | +9.39 to +28.64 | 6/6 |

Take the median of the three windows per launch. In each round,
subtract the single-sender result from the midpoint of the two
four-sender results. The table reports the median of those six
differences. The biggest p99 ratio between identical controls was 2.18×.
Reviewer `allocation_review` independently recomputed these differences
from the recorded rows at 94e944e0.

## Does changing the load generator explain p99?

Keep four senders, the two CPU sets and the server unchanged. Set Go's
`GOMAXPROCS` only for the client. This limits how many threads can
execute Go code simultaneously. It does not pin individual goroutines.
Use one launch at 1 and two at 2 in each [new round](client.jsonl).
The same calculation now compares 2 against 1. Another 1,080,000
timed GETs passed without a replacement.

| Metric | 2 minus 1 | Range across rounds |
|---|---:|---:|
| GET/s | −646 | −9,463 to +2,463 |
| Client p99 µs | −61 | −723 to +943 |
| Server CPU µs/GET | +6.04 | −1.65 to +78.59 |
| Server runnable wait µs/GET | +5.24 | −9.19 to +45.49 |
| Client CPU µs/GET | +11.62 | +0.30 to +44.60 |
| Client runnable wait µs/GET | +1.83 | −3.06 to +22.48 |

Both controls had lower p99 than the single-slot client in just one
round. They had higher p99 in two and split in three. Even the controls
differed by up to 1.89×. Keep the original runtime settings. This series
does not establish that changing Go parallelism fixes tail latency.

## How much does process age matter?

Here are the first and third windows of the sender experiment. Each
cell is a median across six processes. PSS is a process memory snapshot.
The allocation counter measures new managed bytes.

| Senders | Server CPU µs/GET | Tiered JIT thread µs/GET | Allocated B/GET | PSS MiB |
|---|---:|---:|---:|---:|
| One | 145.57 → 91.46 | 12.53 → 0.49 | 544 → 544 | 77.93 → 90.89 |
| Four | 85.39 → 58.01 | 12.08 → 1.30 | 536 → 576 | 73.22 → 93.19 |
| Four repeat | 90.68 → 64.96 | 18.95 → 6.15 | 536 → 544 | 74.23 → 91.74 |

The named JIT thread accounts for only some compilation. These short
runs show why a comparison should preserve early and later results.
They cannot establish steady state, a memory bound or a speed ranking
against another server.

## Measurement boundaries

The [collector](run.py) reads two different kinds of Linux counters.

- **CPU** comes from the process clock. This includes all threads,
  including any that exit before the second scan.
- **Runnable wait** comes from the second field in each task's
  [schedstat](https://docs.kernel.org/scheduler/sched-stats.html).
  It counts time ready to run and waiting for a CPU. A sleeping
  thread and an item still queued inside a runtime need not accrue any.
  Sums across threads overlap. Dividing by GETs gives aggregate cost
  per operation. It cannot assign a delay to the request at p99.

The [thread scans](clocks.py) match task ID, start time and name at
both ends. A task can start and exit between scans. CPU left after
subtracting the matched tasks is a signed residual. There is no
equivalent process total for runnable wait. Names identify broad
roles only. The replay rejects a missing worker, socket or tiered JIT
group on this .NET build.

The client times each exchange from acquiring a socket through
checking the body. Its throughput interval stops before sorting.
The process clocks also cover the client's sort and report. The
thread scans bracket both process clocks and occur while the client
is paused. Pauses can give background work time between windows.

The [calibration](calibration.json) pinned a busy task to one CPU,
then pinned two competitors to it. Runnable wait rose from 6.8% of
wall time to 50.3% and 49.6%. The check requires at least a ten
percentage point increase for each competitor.

Across both series there were no recorded cgroup throttle events
during any measured interval. The longest combined scan took 16.41 ms.
In the sender series the scans saw 10 newly present server threads
and four client threads across the 54 windows. The largest absolute
CPU residuals were 21.65 and 10.28 µs/GET. In the parallelism series
the scans saw 23 added server threads and three added client threads.
Residuals reached 36.88 and 19.44 µs/GET. Keep the process CPU totals
even where thread-level attribution is incomplete.

## Reproduce

Linux x86-64, cgroup v2 with a four-CPU quota, Go 1.27.5, Python
3.12.14, .NET SDK 11.0.101, runtime 11.0.1, server GC. The client
used CPUs 0–1 and the server 2–3. We reused the stock streaming app
and client source from the [previous build](../../threadpool/latency/reuse/queued/build.py).
The server and build inputs were unchanged between af31bbde and
c012fdab. No modified server binary enters these measurements.

Replay from the repository root with

```sh
source env.sh
m=bench.csharp.cpu.runnable
python -m "$m.report"
python -m "$m.report" --client
python -m unittest "$m.test_clocks" "$m.test_report"
```

For fresh captures use an empty directory, four available CPUs, a
file descriptor limit above 1,024 and no inherited runtime overrides.
The shared build command also creates two experimental servers. The
runner selects only `stock`.

```sh
work=$(mktemp -d)
mkdir -p ../scratch/wire
lock=../scratch/wire/timing.lock
python -m bench.csharp.threadpool.latency.reuse.queued.build "$work"
python -m "$m.build" "$work"
flock "$lock" python -m "$m.calibrate" > "$work/calibration.json"
flock "$lock" unshare --user --map-root-user --net \
    python tools/netns.py python -m "$m.run" "$work" > "$work/windows.jsonl"
flock "$lock" unshare --user --map-root-user --net \
    python tools/netns.py python -m "$m.run" "$work" --client > "$work/client.jsonl"
python -m "$m.report" "$work/windows.jsonl"
python -m "$m.report" --client "$work/client.jsonl"
```
