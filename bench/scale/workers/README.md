# Can Blood hold 10,000 connections with eight workers?

**Yes, on this workload.** The old driver skipped Blood above 166
sockets because the listener needed a thread per connection. The
[current listener](../../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection)
can wait for input without holding a worker. It passed all 155,000
measured GETs on its original sockets. The process had ten threads
at both ends of every pause, at 1,000 and 10,000 connections alike.

This fixes a gap in the [active](../active/) and [quiet](../idle/)
comparisons. Fresh captures run Blood and record the requested worker
and connection counts. Replay keeps the original unsupported rows.
It rejects a worker-limit placeholder on a pool run and rejects a
mixture of old and new listener records.

## A wave of 1,000 GETs

Each of five shuffled rounds started one fresh process per entry.
The [driver](../active/main.go) warmed 1,000 sockets and released
20 waves of 1,000 requests. It checked the status, framing and exact
three-byte body of every reply before starting another wave.
[All 500,000 timed GETs](active.jsonl) passed. Columns are medians
of five trials. Time runs from release to the checked reply.

| Server | GET/s | Server CPU µs/GET | p50 ms | p99 ms | Dispatch p99 ms | Exchange p99 ms | Peak PSS MiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| Blood | 85,240 | 11.79 | 5.69 | 14.20 | 6.31 | 11.65 | 2.65 |
| nginx | 47,695 | 20.73 | 9.86 | 22.00 | 4.73 | 19.73 | 3.30 |
| nginx ×4 | 123,940 | 15.47 | 4.79 | 9.53 | 6.40 | 7.77 | 8.75 |
| nginx ×4 repeat | 121,130 | 15.69 | 5.11 | 12.30 | 6.92 | 8.48 | 8.73 |
| Go | 95,947 | 26.64 | 6.45 | 19.58 | 8.04 | 14.30 | 40.60 |

Compared within each round, Blood used less CPU and served fewer
GETs per second than either four-worker nginx entry in **five of
five rounds**. Median ratios were 0.767 and 0.771 for CPU, 0.690
and 0.702 for throughput. Repeating nginx changed p99 by a factor
of 0.98 to 2.31. Both client scheduling and server work matter.
This shared four-CPU quota cannot establish a general speed ranking.

## The first GET after a quiet interval

Sixteen client workers warmed the sockets, followed by a common
two-second pause, then a single wave. Every trial checked one more
GET on a new connection after closing the original sockets.
[All 275,000 post-pause GETs](quiet.jsonl) passed. CPU during the
pause is process CPU in milliseconds per second. A displayed zero
can reflect clock resolution. PSS counts process pages proportionally
and excludes kernel socket memory. The active peak above is sampled.

| Connections | Server | Quiet CPU ms/s | Paused PSS MiB | p50 ms | p99 ms | Dispatch p99 ms | Exchange p99 ms |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1,000 | Blood | 1.22 | 2.27 | 8.78 | 14.14 | 8.28 | 8.23 |
| | nginx | 0.00 | 3.30 | 13.37 | 24.82 | 7.15 | 17.65 |
| | nginx ×4 | 0.00 | 8.73 | 11.32 | 13.31 | 10.46 | 10.58 |
| | nginx ×4 repeat | 0.00 | 8.72 | 11.96 | 13.17 | 12.52 | 10.77 |
| | Go | 0.00 | 27.62 | 13.74 | 15.60 | 13.44 | 13.09 |
| 10,000 | Blood | 0.92 | 5.73 | 74.83 | 139.33 | 64.77 | 74.58 |
| | nginx | 0.00 | 10.98 | 114.86 | 236.90 | 50.12 | 200.02 |
| | nginx ×4 | 0.00 | 25.84 | 113.02 | 128.45 | 100.23 | 93.75 |
| | nginx ×4 repeat | 0.00 | 25.85 | 119.07 | 126.26 | 110.18 | 107.07 |
| | Go | 0.00 | 200.70 | 172.47 | 181.39 | 160.57 | 156.73 |

Blood held less process memory than each reference in every paired
round. At 10,000 it used 5.57 MiB even before warmup. Dividing the
whole process by the count of sockets would misstate the cost of
one more connection. The longest [client gap](../idle/Window.lean)
on Blood was 2.788 s. We kept the ten-second next-head deadline.

The [store](../../../comparison/boundary/blood/main.blood) used
eight workers and 24 spare connection slots. The spare slots matter.
This comparison cannot qualify reuse at saturation. The
[failed admission trials](../../../tests/server/admission/handover/window/watch/batch/qualification/parked/)
remain open under [#303](https://github.com/davidfowl/wirelab/issues/303).

## What can we infer from separate percentiles?

Dispatch ends when the client starts writing. Exchange includes the
write, transport, service and client validation. Their sum gives one
request’s latency. Their p99s can refer to different requests.

For example, among 100 clients one spends a millisecond waiting to
write and another spends a millisecond in exchange. All other times
are zero. Each component has p99 zero. Total latency has p99 one ms.

[Lean](Latency.lean) proves an upper bound for any nearest rank. At
least 99% of requests have dispatch at most its p99. Each exchange
takes at most its maximum. The converse holds with the roles reversed.
Both [active](../active/report.py) and [idle](../idle/report.py) replay
now check the tighter of these two bounds, allowing one printed unit
(0.01 µs) for rounding. This catches impossible summaries. It assumes
a common clock and accurate ranks. Aggregate data cannot reconstruct
the original timestamps or authenticate [binary identities](artifacts.json).

## Reproduce

Use Linux x64 with at least 16,384 file descriptors per process.
Sources at [5f0b4589](https://github.com/davidfowl/wirelab/tree/5f0b4589),
Blood 0.0.19, Go 1.27.5 and [pinned nginx](../../../comparison/boundary/build-nginx.sh)
1.31.12. These commands start at the repository root.

```bash
set -e
source env.sh
mod=bench.scale.workers
python -B -m "$mod.report"
python -B -m unittest "$mod.test_workers" bench.scale.active.test_active bench.scale.idle.test_report
lean -DwarningAsError=true bench/scale/workers/Latency.lean

job=$(mktemp -d)
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$job/nginx-build"
go build -o "$job/go-origin" comparison/boundary/origin.go
go build -o "$job/active" bench/scale/active/main.go
(cd comparison/boundary/blood && blood check && blood lint && blood build -o store)
python tools/netns.py python -B -m "$mod.capture" --load "$job/active" \
    --go-origin "$job/go-origin" --nginx "$job/nginx-build/objs/nginx" "$job/results"
python -B -m "$mod.report" "$job/results"
```

A first isolated launch stopped after one Blood trial. The namespace
mapped the caller to root and nginx could not change a temporary
directory to its default user. We restarted the entire rotation with
`unshare --user --map-current-user --keep-caps --net` before
`python tools/netns.py`. nginx ignored the user directive under the
unprivileged account. Both four-worker runs checked for five processes.
The initial attempt contributes no measurements to the tables.
