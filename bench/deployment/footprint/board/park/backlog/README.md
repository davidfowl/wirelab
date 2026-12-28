# Can the listen queue explain a slow start?

[Plan](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8146651369) · [Measurements](trials.jsonl) · [First-read observations](../)

**The larger backlog shortened the dial wave in every batch. Keep the
current default.** The 1,024 setting also missed more HTTP deadlines.
The driver had yet to start writing for 12,297 of its 15,204 late GETs.
A dial improvement alone cannot qualify a new listener setting.

## How long did it take to open 1,000 connections?

Each row covers 18 groups. Times are for the whole group. The server
setup column measures CPU in a separate process, divided by 1,000.

| Requested and observed queue limit | Median dial | Longest dial | Over 1 s | Median setup CPU/socket |
| --- | ---: | ---: | ---: | ---: |
| 128 | 1,104 ms | 2,116 ms | 12 | 44.14 µs |
| 1,024 | 90 ms | 111 ms | 0 | 40.82 µs |
| 128 again | 1,099 ms | 2,164 ms | 10 | 44.72 µs |

Within each batch we sum the three dial waves of each launch and
compare 1,024 against the mean of the two 128 launches. The median
change over six batches was −88.71%. The larger backlog beat both
controls in all six. The corresponding server setup CPU change was
−23.46%, beating both in four. All 22 slow groups occurred in the
first two groups of a process. The third group alone would have
missed this result.

## What happened once the sockets were open?

All 972,000 GETs passed content checks. Each row covers 288,000 paced
GETs in 288 waves. PSS and scheduled p99 are medians of the final
group per launch. No group reported quota throttling.

| Limit | Late waves | Late GETs | Before write | PSS | Scheduled p99 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 128 | 5 | 3,903 | 1,561 | 25.88 MiB | 19.95 ms |
| 1,024 | 17 | 15,204 | 12,297 | 25.78 MiB | 21.70 ms |
| 128 again | 7 | 6,346 | 3,865 | 25.58 MiB | 37.72 ms |

The [original checks](../../../budget26/factors/#what-passed-the-first-comparison)
compare each batch before taking the median. With 1,024 the first
group's scheduled p99 rose 285.95% and timed CPU rose 2.26%. The last
group's scheduled p99 fell 12.22% and timed CPU fell 1.65%. Open and
drained PSS failed to beat both controls in every batch. The controls
themselves differed by up to 154.89% of their mean on final scheduled
p99. We cannot assign those misses to the server or claim a speed
ranking. A shorter dial also changes how soon the driver starts
sending. A useful control would hold the time from launch to first
GET fixed across the two settings. The [follow-up](release/) sets a
common earliest warmup and records each dial separately.

[Replay](report.py) checks every observed backlog, both executables,
four live socket counts including reuse, drain and the server process CPU
budget. Lean checked 864 wave decisions, 54 counts of first and
continuing misses, and six paired memory and CPU decisions. Vigil
judged 810 adjacent wave pairs. Neither proves how this kernel queues
connection attempts.

## What do existing servers ask for?

The pinned [Kestrel socket transport](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/SocketTransportOptions.cs#L57)
defaults to 512. [nginx on Linux](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/os/unix/ngx_linux_config.h#L115)
defines 511. [Node](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/net.js#L2533-L2536)
passes 511 when the caller supplies no backlog.
[Go on Linux](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/sock_linux.go#L33-L53)
reads the system limit. These are choices in the source. No upstream
server ran here. We picked 1,024 to match the configured number of
WireLab slots. The active connection limit and the queue of connections
waiting for accept are separate resources.

## What changed?

[The host](host.patch) starts a TcpListener with the configured backlog
and hands its socket to the public streaming API. Both settings use
that same borrowed-listener path. WireLab leaves the host's binding
alone. We reuse the original Http11.dll and the same .NET 11 Native AOT
executable for all launches. The single argument chooses the backlog.
The app still serves the same seeded task revision.

A preliminary check using ss returned zero for both settings, so we
stopped before measuring. The host now reads Linux TCP_INFO on its own
listening socket after Start. On Linux x64 the field at byte offset 28
(tcpi_sacked) gives the effective accept backlog on a listener. Each
launch checks the value once and records it with all three groups.
The machine's somaxconn was 4,096. We did not measure queue occupancy,
retransmissions, the SYN queue or kernel memory.

Each of the six permutations runs once. Every launch receives three
waves of 1,000 new TCP connections on loopback. Four dial workers share
one Go execution slot. All clients wait for the [descriptor check](../../nginx/phases/)
before sending. This uses no instrumented server pauses and cannot
confirm that every HTTP read was pending. Server setup CPU covers
driver launch through this census. Dial time is an independent client
wall clock. Each socket then carries the first GET, 16 paced GETs with
1,000 senders and a final reuse check. Only paced GETs have the 50 ms
deadline. All connections drain before the next group.

## Reproduce

Use the [board toolchain](../../#reproduce) on Linux x64. The captures
use a loopback port lock, two server CPUs, CPU 4 for the driver and four
CPUs of shared quota. Run the live measurements without competing jobs.

```bash
set -e
source env.sh
umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=2
d=bench/deployment/footprint/board/park
m=bench.deployment.footprint.board.park.backlog
bash scripts/ci/vigil.sh
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
out=$(mktemp -d)
bash "$d/backlog/build.sh" "$out"
bash "$d/client.sh" "$out"
taskset -c 0,1 python -B -m "$m.capture" "$out"
python -B -m "$m.report" "$out"
```
