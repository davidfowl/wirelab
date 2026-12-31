[Origin budgets](../../#release-limits) · [Direct comparison](../../slots/#how-many-workers-does-a-64-slot-origin-need) · [#507](https://github.com/davidfowl/wirelab/issues/507)

# Can eight Rattle workers sustain 200 offers per second behind nginx?

**This setup missed the target in all 20 windows.** We checked 85.14%
of the scheduled replies. The goal was at least 99% in each 30 seconds,
with a scheduled-to-checked p99 of at most 100 ms. The best window
checked 5,416 of 6,000. Even the lowest window p99 was 277.89 ms.

| Steady traffic | [10 minutes](steady-windows.csv) | [First 30 seconds](steady-windows.csv) | [30 seconds with a separate driver CPU](separate-windows.csv) |
|---|---:|---:|---:|
| Scheduled | 120,000 | 6,000 | 6,000 |
| Checked | 102,166 | 5,044 | 5,724 |
| Explicit upload refusals | 99 | 2 | 7 |
| Skipped while previous request outstanding | 9,034 | 432 | 185 |
| Skipped on a free lane | 8,701 | 522 | 84 |
| Failed attempts | 0 | 0 | 0 |
| Start delay p99 | 93.40 ms | 93.74 ms | 83.52 ms |
| Scheduled to checked p99 | 393.69 ms | 395.45 ms | 283.38 ms |

All 102,265 steady attempts matched the nginx log. The 17,735 skipped
turns expired before a request was sent. On a busy lane the previous
response was still outstanding at expiry. That includes proxy time and
client scheduling. There was no previous request in the way for the
other 8,701. The slowest small GET took 1.57 seconds from start to check.
Separately, four background uploads failed with `ValueError`. The
record lacks the reason for each error. Another 4,268 burst uploads
succeeded and 2,896 were refused.

**Memory and recovery held in this trial.** Peak observed RSS reached
58,272 KiB (56.91 MiB), below the 66,836 KiB allowance. We used the
largest of all RSS and high-water readings because a sample exceeded
the kernel's final high-water value. The largest CPU interval covering
a 30-second window used 47.49 origin CPU-seconds against a budget of 90.
At 3.461 seconds after cutoff a fresh GET had passed, the full 32 MiB
of credit had returned, the socket count was back to two and there were
no queued connections, active peers or pending bytes. Both runs drained.

**CPU placement matters.** During the last six minutes the driver and
nginx used 146.98 and 177.69 CPU-seconds respectively on one CPU.
Moving nginx off that CPU coincided with fewer skipped starts in the
short comparison. It still missed the latency and coverage targets.
A single short comparison cannot attribute the delay to the origin or
predict performance on separate hosts. Keep the release settings unchanged.

Codex reviewer `ci_part_three` independently recomputed the ten-minute
totals, deadlines, percentiles, CPU and RSS and matched the route and
status of every steady offer against the retained log.

## What was held constant?

On 31 December 2026 we used the same [native development host](../../../../../evidence/server_build/536dad52/slots.jsonl)
in both trials. Its SHA-256, also checked against the native verdict, was
`ab91e5b0dbe9dbc8ee756c72750e37e3f6de70e7f60c350c6732e4ab8d3c4628`.
The [nginx 1.31.12 binary](../../../../../evidence/server_build/1b9c934e/interop/SHA256SUMS)
ran two workers with the [paced configuration](../../paced.conf.in).
It allows 56 simultaneous upstream requests, disables retries and
buffering, and closes each upstream connection after one request.
The origin had 64 slots, eight workers and 32 MiB of upload credit.
We checked its arguments at process startup.

The [driver](../../proxied.py) scheduled 200 offers per second across
20 lanes. Each sweep offered 14 small GETs, three downloads and three
uploads. Slow headers, paused readers, disconnects and bursts of
sixteen 4 MiB uploads ran alongside them. Background traffic consumes
CPU and memory but does not enter the steady percentiles.

Each process ran on private Linux loopback in a shared group with a
four-core quota, five visible CPUs and a 16 GiB memory limit. Rattle
ran on CPUs 1–4. The driver used CPU 0. The ten-minute trial put nginx
on CPU 0 too. The short comparison moved nginx to CPUs 1–4 with Rattle.
This changes contention on both sides. Neither run had a separate driver
host, a 512 MiB origin group or paired release artifacts.

## How to replay the observations

The compressed records contain each scheduled turn, nginx's steady
attempt log, outcome counters, recovery checks and shutdown status.
The scorer checks offer IDs, paths and statuses against those turns.
It retains the 64-worker release setting. The reduced worker count
therefore always raises a settings mismatch. The short comparison also
fails duration. Neither condition removes any traffic failure.

```sh
dir=bench/soak/origin/retained/rattle-eight
python3 -B -m bench.soak.origin.continuous "$dir/steady.jsonl.gz" --rate 200
python3 -B -m bench.soak.origin.continuous "$dir/separate.jsonl.gz" --rate 200
```

For a fresh diagnostic, build the load host and supply the path to
nginx. The command below selects the same load and limits. It inherits
CPU placement from the caller. The original ten-minute run selected
eight workers in a temporary launcher using the [ec1c34ea driver](https://github.com/davidfowl/wirelab/blob/ec1c34ea/bench/soak/origin/proxied.py).
The short run used the new option. Neither changed a release plan.

```sh
python3 -B tools/netns.py python3 -B -m bench.soak.origin.proxied Rattle "$nginx" \
  --rate 200 --seconds 600 --control-workers 8 --outcomes --output trial.jsonl
```

## What do the CPU and memory columns mean?

The [long](steady-memory.csv) and [short](separate-memory.csv) samples
record process CPU ticks at 100 Hz, resident memory, peak resident memory
and thread count roughly once a second. Timestamps use the same monotonic
clock as the traffic record. Each window's CPU delta spans the readings
immediately outside its scheduled boundaries. The spans overlap and
include extra time. Do not sum them. Peak RSS is cumulative since launch.
No measurement here establishes the cgroup charge or quiet growth over
repeated runs.

[Separate process readings](steady-edges.csv) begin four minutes into
the long trial. Each sample brackets sequential reads of the driver,
nginx master and two workers, then the origin. Times are relative to
the first scheduled offer. No reading covers unrelated work on the host.

## Does a stalled download still need a dedicated worker?

**The adapter can now keep serving with a single worker.** In the
[route check](../../../rattle/routes.py), hold a 16 MiB download while
a second connection asks for a marker. The original `Response::stream`
host above timed out waiting one second for the marker. The new
[`Response::pieces` host](../../../../../src/rattle/checks/soak.rs)
answered in 1.029 ms on the resume path and 7.175 ms on expiry. Both
paths showed 3,735,552 bytes queued before and after the marker.

On resume we checked all 16 MiB and the next reply in order. On expiry
the client received 49,152 matching bytes before reset at about two
seconds. Both checks recovered before a clean stop. [Vigil](../../../../../spec/vigil/writer_pressure.vigil)
judged the event order. The [driver](../../../../../conformance/writer_pressure.py)
checked actual times and bytes. These observations cover two schedules.
They do not show how often the worker parks in the mixed workload.

In a [single 30-second pair](pieces.csv), we ran the old host first,
then the new one. Both used the short comparison settings above,
including a separate CPU for the driver, eight workers, 64 slots and
`--outcomes`. Each offered 6,000 steady requests with the same
background workload. Burst and reset counts depend on how quickly
the previous operation finished. Concurrent Blood and .NET jobs
overlapped the comparison, particularly the second window.

| 30 seconds behind nginx | Stream | Pieces |
|---|---:|---:|
| Checked steady replies | 4,035 | 4,572 |
| Steady upload refusals | 4 | 21 |
| Busy / late skips | 1,158 / 803 | 994 / 413 |
| Scheduled to checked p99 | 842.42 ms | 796.21 ms |
| Slowest small GET from start | 1.27 s | 1.64 s |
| Burst uploads checked / refused | 160 / 112 | 121 / 151 |
| Origin peak at end | 44,164 KiB | 40,648 KiB |
| Origin CPU | 42.47 s | 39.49 s |
| Recovery after cutoff | 2.54 s | 3.14 s |

**Both missed coverage and latency.** Both drained with full credit and
no failed attempts. More steady replies completed in the second window,
but more uploads were refused and the slowest small GET took longer.
This pair cannot establish a speedup or qualify a release. Process CPU
covers the traffic call including cleanup. Origin peak is the larger of
RSS and high-water values at each endpoint. Steal ticks are CPU 0's
host-wide counter delta at 100 Hz.

The changed load adapter used the same library sources and driver as
[the control](https://github.com/davidfowl/wirelab/tree/c2ed1fb7).
We replayed the native Rattle compiler actions with cached dependencies,
rebuilding the library and load adapter. The adapter executable and
verdict both hashed to
`bbb32a052451e83ef2833a1283592f1111efebd3785213ae6ea967d91d7d68c4`.
Both 8-worker and 64-worker checks at 64 slots counted exactly 14
completed route exchanges. The earlier ten-minute result applies to
the original adapter.
