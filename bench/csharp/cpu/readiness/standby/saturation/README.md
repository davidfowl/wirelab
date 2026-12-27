[Worker startup](../) / [C# example](../../../../../../examples/blocking/) / [#295](https://github.com/davidfowl/wirelab/issues/295)

# Can HTTP still release 32 blocked jobs?

**Yes in all 256 measured rounds.** The application filled all 32
worker slots, rejected excess work, answered health checks and accepted
an HTTP release. Every host refilled all 32 slots for 63 more rounds
and drained cleanly. All 74,180 exchanges completed. This includes
intentional 503 responses and the warmups.

This is a test of the [example's dependency limit](../../../../../../examples/blocking/BlockingApplication.cs).
The listener still had spare connection slots. A release request needs
a connection of its own, so keep capacity available for it.

## Where the latency went

Each row is one process in capture order at `c145dec0`. Each served
8,192 health checks and 8,192 excess work requests. The [driver](run.py)
expects a 200 with `ok` or a 503 with `busy`, respectively. The p99
is the nearest rank across each group, from scheduled start to verified
reply. All times are milliseconds. The last column measures the slowest
interval from starting the release request to verifying all 32 owner
replies, including the 204 release response.

| Startup | First fill | Later fill median | Health p99 | Busy p99 | Health misses | Busy misses | Slowest release to all replies |
|---|---:|---:|---:|---:|---:|---:|---:|
| Eager | 12.36 | 2.22 | 51.57 | 51.76 | 87 | 83 | 54.33 |
| On demand | 18.73 | 2.03 | 33.03 | 31.85 | 18 | 19 | 59.19 |
| On demand | 18.11 | 2.04 | 17.51 | 17.40 | 7 | 6 | 19.23 |
| Eager | 8.97 | 1.60 | 11.50 | 12.10 | 25 | 19 | 49.53 |

**264 of 65,536 probes missed their shared 500 ms window.** Of those,
86 were waiting on a previous reply on the same connection, 37 were
eligible but had yet to start, and 141 had started without a verified
reply. The last scheduled request had just 1.953125 ms to finish. The
driver sends the release only after checking every probe, so a late
reply stays a miss even when it precedes the release.

A separate clean build ran seven rounds in each mode. The eager run
met 1,792/1,792 deadlines and the on-demand run met 1,720/1,792. Its
last round both renewed the probe connections and closed every socket.
These independent checks cover the renewal boundary. They are separate
from the [four recorded runs](runs.jsonl.xz). The shared machine and
the variation between identical modes preclude ranking the modes.

## What happened to the memory savings?

On-demand startup saved about 1 MiB before the first burst. After the
burst, both modes kept all 32 workers. The first post-burst PSS
readings were within 0.17 MiB of one another. By the end, each process
held considerably more memory. These snapshots do not establish a
steady state or identify what remained live.
The [four-wave follow-up](RETENTION.md) separates the cost of the
measurement itself and tracks memory through shutdown.

| Startup | Warm PSS MiB | After first burst | After 64 | CPU µs/exchange | Managed B allocated/exchange | Exchanges/s |
|---|---:|---:|---:|---:|---:|---:|
| Eager | 34.94 | 36.80 | 57.40 | 636 | 812 | 528.5 |
| On demand | 34.00 | 36.63 | 60.47 | 620 | 812 | 533.1 |
| On demand | 34.00 | 36.65 | 58.12 | 587 | 808 | 534.2 |
| Eager | 35.00 | 36.73 | 58.48 | 553 | 809 | 534.2 |

CPU and allocation deltas cover the [server process](../Host/Saturation.cs)
during each round, including application and control work. Divide by
18,496 measured exchanges per host. Eager constructor work, warmup
and work between rounds fall outside those counters. Exchanges/s uses
the client's elapsed time across all 64 rounds, including pauses and
connection renewal. The offered rate is paced. These 35-second runs
exercise a full dependency pool and leave maximum server throughput
and long-term memory use open.

## Repeat the schedule

1. Warm 49 loopback connections. Keep 32 for owners, 16 for probes
   and one for release. Wait for a signal from every admitted job.
2. Alternate health and work on each probe socket for 16 exchanges.
   This exercises reuse after a 503. Retire these connections every
   six rounds, checking EOF before replacement. Owners and release
   use their original sockets through the last round.
3. Require no readable owner reply at the pre-release check. Send
   `POST /release`, require a 204 without Content-Length, then check
   all owner replies for 200 and `done`. Reset after completion.
4. Require clean EOF on final replies, exact exchange counts and a
   drained listener. A successful capture must contain all four hosts.

Run from the repository root. The [Lean replay](../../mixed/Backlog.lean)
checks timing and deadline arithmetic. It trusts the driver's timestamps
and wire checks. The [worker model](../model/) covers three submissions
and two slots. It cannot prove progress for these 32-worker hosts.

```sh
source env.sh
d=bench/csharp/cpu/readiness/standby
m=bench.csharp.cpu.readiness.standby.saturation
file="$d/saturation/runs.jsonl.xz"
python -m unittest "$m.test_report"
python -m "$m.report" "$file"
python -m "$m.report" "$file" --trace |
  lean -DwarningAsError=true --run "$d/../mixed/Backlog.lean" saturation
```

For a fresh capture, allow about three minutes. The original run used
Linux with a shared four-CPU quota, client CPUs 0–1, server CPUs 2–3,
Python 3.12.14, .NET SDK 11.0.101, runtime 11.0.1 and server GC.
The client reads the child process's Linux `smaps_rollup` for PSS.

```sh
work=$(mktemp -d)
mkdir -p ../scratch/wire
dotnet build "$d/Host" -c Release --disable-build-servers -o "$work/out"
flock ../scratch/wire/timing.lock taskset -c 0,1 \
  unshare --user --map-root-user --net python tools/netns.py \
  python -m "$m.run" "$work/out/Standby.dll" > "$work/runs.jsonl"
python -m "$m.report" "$work/runs.jsonl"
```
