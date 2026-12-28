# How much does the same task board read cost on nginx?

[Plan](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8145683662) · [Recorded launches](trials.jsonl) · [Board implementation and experiment](../)

**nginx held 5.20 MiB after the third group of 1,000 connections. The
original C# board held 33.55 MiB and the cached board held 23.81 MiB.**
The cached board used less CPU on the final timed reads but more CPU
over the complete workload. Keep the original application. The
[memory target](https://github.com/davidfowl/wirelab/issues/296) remains open.

## How much stayed resident?

Medians of six launches in MiB of process PSS. Ready is before the seed
PUT. Each group ends with 1,000 sockets open. Empty is at least 250 ms
after all sockets in the last group drained.

| Server | Ready | Group 1 | Group 2 | Group 3 | Empty |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original | 4.43 | 14.63 | 22.58 | 33.55 | 33.56 |
| Cached | 4.59 | 13.20 | 17.19 | 23.81 | 25.14 |
| Original again | 4.38 | 14.62 | 22.44 | 33.46 | 33.47 |
| nginx | 4.64 | 5.20 | 5.21 | 5.20 | 4.99 |

The final group's median anonymous PSS was 31.09 MiB on the original,
21.29 on the cached board and 4.34 on nginx. Closing all sockets did
little to reduce the C# footprint. PSS alone cannot distinguish live
objects from unused pages retained by the allocator. See the
[separate GC observations](../) on the four-CPU server.

## Why does the CPU comparison reverse?

Each row shows medians. CPU is in µs per GET. Whole covers all 54,000
GETs per launch. The other columns cover the final 16,000 timed GETs.

| Server | Whole CPU | Timed server CPU | Timed driver CPU | GET/s | Scheduled p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original | 21.87 | 16.98 | 16.77 | 20,887 | 31.15 |
| Cached | 22.22 | 15.74 | 16.68 | 20,886 | 25.03 |
| Original again | 21.14 | 16.41 | 16.52 | 20,920 | 33.29 |
| nginx | 20.13 | 18.32 | 20.94 | 20,753 | 56.38 |

Compare cached to nginx within each round, then take the median of those
six percentage changes. Final timed server CPU fell **12.36%**. It fell
13.15% when nginx ran first and 11.57% when nginx ran last. Whole CPU
rose **7.50%** overall, 0.97% with nginx first and 18.97% with nginx last.
Paired percentage changes can differ from ratios of the column medians.

To see what contributes to the difference, divide each component by
**all** GETs and take the arithmetic mean across six launches. These
columns add up to the last column before rounding.

| Mean server µs per GET | Timed waves | Close | Remaining work | Whole |
| --- | ---: | ---: | ---: | ---: |
| Original | 15.375 | 1.613 | 6.171 | 23.159 |
| Cached | 15.013 | 1.904 | 5.962 | 22.879 |
| Original again | 14.282 | 1.473 | 5.919 | 21.673 |
| nginx | 17.149 | 0.619 | 3.618 | 21.386 |

The cached board saved 2.136 µs in timed waves but spent 1.285 µs
more on close and 2.344 µs more elsewhere. The remainder includes
acceptance, warmup, the final reuse GET and any work between windows.
It cannot tell us which of those to optimize first.

## Which checks failed?

All 1,296,000 GETs passed response checks. Of those, 1,152,000 had
50 ms deadlines. Each row below covers 288,000 timed GETs across three
groups in six launches. A wave is late if even one reply is unchecked.

| Server | Late waves | Late GETs | Of those, before client write |
| --- | ---: | ---: | ---: |
| Original | 7 | 6,244 | 3,407 |
| Cached | 6 | 4,760 | 2,769 |
| Original again | 3 | 1,921 | 0 |
| nginx | 23 | 18,843 | 13,860 |

No group recorded quota throttling. The two nginx workers each held
412–588 connections. The schedule fixes offered load. With 16 waves
there are only 15 full intervals before the last release, so measured
rates can exceed 20,000 GET/s. The cached rate exceeded nginx by 6.04%
in round 3 group 3 and by 15.78% in round 6 group 1. Retain those runs.
These numbers cannot establish peak capacity or a speed ranking.

Against the mean of both original controls in each round, caching
passed the [original memory and CPU checks](../../budget26/factors/#what-passed-the-first-comparison).
The final rate fell 0.14%. Release p99 rose 1.80%, write-to-check p99
rose 8.08% and scheduled p99 rose 0.14%. All four miss the original
thresholds. The identical controls themselves differed by up to 70.88%
of their mean on scheduled p99. Keep the [earlier failures](../cpus/).

Lean replayed 1,152 wave decisions, 72 group counts and six paired board
CPU and memory decisions. [Vigil](../../../../../vigil/models/pacing.vigil)
judged 1,080 adjacent wave pairs. The client observations cannot locate a
server delay. [Separate diagnostic runs](../marks/) recorded both sides.

## What work is shared?

One Go client issues `GET /tasks/1` on 1,000 persistent sockets.
Every response must be 200 with exactly one `Content-Type: text/plain`,
one `ETag: "1"`, length 1,024 and the same 1,024 bytes. A single
conditional PUT creates the revision before timing. The driver checks
the warmup, 16 timed waves and the final reuse on every socket. It
replaces the entire group twice without restarting the server.

The C# task board looks up the revision on each request. The
[experiment](../cache.patch) constructs responses when saving the task
and indexes the request headers. The [nginx fixture](host.py) uses DAV
to create a file, serves it with `sendfile` and sets the first revision's
ETag explicitly. The comparison covers repeated reads of one revision.
It says nothing about the cost or semantics of later edits, conditional
updates or concurrent writers. Other response fields can differ.

## Accounting

Both servers run on CPUs 0–1. The driver uses CPU 4 and one Go execution
slot. The host has four CPUs of shared quota. nginx uses two workers
and a master. The worker connection allowance of 4,096 includes internal
descriptors. The board's admission limit is 1,024. We hold actual clients
at 1,000 and do not compare maximum admission capacity.

All six orders of the original board, experiment and duplicate original
run once. nginx runs first in odd rounds and last in even rounds. The
orders are mirrored. Each board variant both precedes and follows nginx
once. nginx never occupies a middle position. The report separates the
two orders to make that limitation visible.

At each group the runner samples the process clocks for timed GETs and
close separately. Whole CPU covers all three groups after seeding, with
connection setup, warmup, reuse and drain included. Each clock includes
user and kernel CPU on all threads. The driver clock is measured
separately. The close window includes the observer's drain and memory
checks. It cannot be interpreted as socket close latency.

PSS counts proportional resident pages across the whole server process
tree. It excludes kernel socket memory and file cache outside the
process mappings. We check the binary, process identity and CPU affinity,
count connected sockets after warmup and timing, check reuse before
closing and require all connections to drain. The report checks worker
CPU sums and rejects counts that omit workers or double count time.

## Reproduce

Use the [board toolchain](../#reproduce) on Linux x64 with the CPU
layout above. A live run requires an unprivileged user. These runs used
the repository's loopback port lock. The archived nginx 1.31.12 binary
matches the [previous comparison](../../budget26/paced/) and comes from
[52f869bc](https://github.com/nginx/nginx/commit/52f869bc2629281372a8cf5756881d467afec23b).
The runner requires that binary's digest. The archive uses the exact
[original board builds and driver](../confirm.jsonl).

```bash
set -e
source env.sh
m=bench.deployment.footprint.board.nginx
d=bench/deployment/footprint/board
bash scripts/ci/vigil.sh
python -B -m "$m.report"
python -B -m unittest "$m.test_report"

umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=2
out=$(mktemp -d)
git submodule update --init --depth 1 -- comparison/sources/nginx
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$out/ref"
cp "$out/ref/objs/nginx" "$out/nginx"
for app in stock cached; do bash "$d/build.sh" "$out" "$app" ordinary; done
bash "$d/client.sh" "$out"
taskset -c 0,1 python -B -m "$m.capture" "$out"
python -B -m "$m.report" "$out"
```
