# What happens when the smaller response buffer grows?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Timed runs](trials.jsonl) · [Allocation probes](probe.jsonl) ·
[Previous three-byte run](../)

**Keep the current library.** The combined C# build passed the CPU
target at both sender counts. Its end memory missed the target in one
round at 1,000 senders. That failure would disappear in a table of
medians. The small GET passed [both checks](../), using the same binaries.

| Senders on 1,000 sockets | CPU per GET | Scheduled p99 | End PSS | Below both stock launches |
| ---: | ---: | ---: | ---: | ---: |
| 4 | −5.21% | −26.72% | −5.19% | 6/6 |
| 1,000 | −9.52% | −17.07% | −7.22% | **5/6** |

Each percentage is the median of six comparisons with the mean of
two stock runs in the same round. We kept the [original rule](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8136232800).
Median paired CPU must be no higher and end PSS must beat both stock
launches every time. PSS is the process share of resident memory.
It excludes kernel socket buffers.

**First round, 1,000 senders.** End PSS reached 16.74 MiB against
15.11 and 15.17. Of the 1,637 KiB excess over their mean, 1,652 KiB
came from anonymous pages, offset by 15 KiB less file-backed memory.
The separate allocation probes cannot identify what occupied those pages.

## What else changed?

All **4,608,000 timed replies** matched. These are medians of six
launches per row. The candidate combines the inlined first read with
the smaller initial response array. In the data it is called `inline`.
Repeat starts a fresh process from the same stock executable.

| Senders | Build | Idle → end MiB | Server / client µs per GET | GET/s | Exchange / scheduled p99 ms | Late waves of 576 |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 4 | Stock | 4.58 → 15.11 | 12.31 / 13.05 | 20,152 | 0.27 / 36.88 | 6 |
| 4 | Combined | 4.58 → 14.37 | 11.41 / 13.25 | 20,148 | 0.26 / 23.81 | 2 |
| 4 | Repeat | 4.58 → 15.12 | 11.64 / 12.84 | 20,152 | 0.27 / 27.20 | 4 |
| 4 | nginx | 8.15 → 8.74 | 21.97 / 19.94 | 20,121 | 0.49 / 39.03 | 10 |
| 1,000 | Stock | 4.56 → 15.19 | 11.65 / 14.78 | 20,153 | 14.17 / 39.10 | 4 |
| 1,000 | Combined | 4.54 → 14.37 | 11.06 / 14.58 | 20,145 | 13.66 / 36.16 | 3 |
| 1,000 | Repeat | 4.59 → 15.72 | 12.21 / 15.76 | 20,137 | 17.57 / 36.53 | 4 |
| 1,000 | nginx | 8.15 → 8.74 | 18.92 / 19.66 | 20,128 | 20.90 / 41.06 | 7 |

Scheduled latency includes the wait to start the wave and the client's
turn to write. Exchange latency starts with that write. A wave is late
if its final reply misses the next target. The two stock processes'
CPU readings differed by up to 19.47% of their mean at four senders.
This fixed-rate comparison cannot establish peak speed.

Another 768,000 GETs on instrumented builds measured 304.29–307.73
allocated bytes per GET for combined and 408.66–409.65 for stock.
These are process-wide allocation deltas. Array lengths below measure
a different cost, including work on reused buffers.

## Why would one byte matter?

For a plain persistent 200 with a four-digit Content-Length, the head
occupies 78 bytes. Consider two otherwise identical replies.

| Body | Head + body | First array | Second array | Total output bytes rented |
| ---: | ---: | ---: | ---: | ---: |
| 4,018 | 4,096 | 256 | 4,096 | 4,352 |
| 4,019 | 4,097 | 256 | 8,192 | 8,448 |
| 8,114 | 8,192 | 256 | 8,192 | 8,448 |
| 8,115 | 8,193 | 256 | None | 256 |

The combined build starts with a 256-byte array. The [write placement
rule](../../../../../csharp/idle_buffers/capacity/) still allows the body
and head to share a write if both fit in 8 KiB. The writer then
rents a larger array, copies the head and returns the first one.
Beyond 8 KiB it keeps the original body slice separate. This explains
the drop at 8,115 bytes. Transport writes can still combine slices.

[Growth.lean](Growth.lean) proves that under the model's pool sizes,
the combined writer rents more than stock exactly when the serialized
size is **4,097 through 8,192 bytes**. The excess is at most 256 bytes.
The model assumes an empty writer, a head fitting the first array, a
single nonempty buffered body and a return to idle. It does not predict
the pool's choices, generated bodies, extra fields, a retained buffer
from pipelining, or the cost of copying.

## How we checked the boundary

The [lease audit](leases.py) ran separate instrumented .NET 11 builds
on the watched and portable socket paths. It checked two GETs per
connection at 14 sizes, waiting for a confirmed idle read in between.
All [112 observations](leases.txt) matched the predicted rental counts
and lengths. The input array was always 8,192 bytes. For the timed
body size the candidate rented 2,304 output bytes, stock 8,192.
No lease remained at the next idle wait.

Four controls omitted the request to clear the input array. Two more
omitted it when returning the first output array during growth. The
tracker detected all six and always cleared the actual arrays. This
checks a return request at a specific call site. The measured native
executables have no tracker.

The [report](report.py) compares the seven server and library hashes
with the smaller workload and requires a different client. It checks
the recorded fixture identity on every row. Lean agreed with all
5,376 wave decisions and the original paired gates. The actual socket
reads and the client's byte comparisons remain trusted.

Codex reviewer `admission_gap_reviewer` independently checked the
artifacts and recomputed the paired results from all 56 records.
This second analysis used the same traffic capture.

## What does the client check?

The [driver](client.sh) uses the [same wave schedule](../../paced/)
and [checks](body.patch) the four repetitions of bytes 0 through 255
in every reply. It peeks into the Go reader and discards the checked
bytes. Its tests reject a changed final byte, a truncated body, a wrong
length and the previous three-byte reply. The old and new clients
differ, so compare the servers within each run. Subtracting the two
runs would also measure changes in the driver and host conditions.

Each launch uses a new process, writes the value once, warms all
1,000 connections and then sends 96 waves at 50 ms intervals. Four
senders handle 250 connections each or 1,000 senders handle one each.
A final check reuses every original socket. The application serves
a buffered slice from memory. Four-worker nginx serves a file.
All traffic stays on loopback. The Go driver uses CPU 4 and the servers
use CPUs 0–3 under a shared four-CPU quota.

## Reproduce

From the repository root, use the [same toolchains](../#reproduce)
and keep the pinned revisions available. To replay the archived data
and run the report controls, use the following commands.

```bash
source env.sh
g=bench.deployment.footprint.first_fill.writer.growth
python -B -m "$g.report"
python -B -m unittest "$g.test_report"
```

For a fresh paired comparison, complete the [three-byte run](../#reproduce)
first. Keep its output directory in `$out`. Copy the seven files without
the small driver or any of its symlinks. Reserve the machine while
timing. Use an isolated loopback network where available. This host
denied namespace creation, so we used the existing port lock for timing
and ephemeral ports for the lease audit.

```bash
set -eo pipefail
export DOTNET_PROCESSOR_COUNT=4
large=$(mktemp -d)
cp "$out/nginx" "$large/"
for arm in stock inline; do
    mkdir "$large/$arm"
    cp -r "$out/$arm"/{Store,Probe,jit} "$large/$arm/"
done
bash bench/deployment/footprint/first_fill/writer/growth/client.sh "$large"
taskset -c 0-3 python -B -m "$g.run" "$large" probe
taskset -c 0-3 python -B -m "$g.run" "$large" trials
python -B -m "$g.leases" | sed -n '/^build transport/,$p' > "$large/leases.txt"
python -B -m "$g.report" "$large" "$out"
```
