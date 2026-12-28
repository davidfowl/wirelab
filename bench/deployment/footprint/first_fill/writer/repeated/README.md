# How much memory stays after 3,000 clients leave?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Raw observations](trials.jsonl) · [Recount](report.py)

**A single group understated memory use.** With 1,000 senders, the
combined C# build used about 14.4 MiB at the end of group one. After
three groups disconnected it still held **33.01–33.68 MiB** with zero
established sockets. Stock held **36.52–40.81 MiB**. Four-worker nginx
held **8.78–8.82 MiB**. These are process readings after two seconds
of silence. Three groups cannot establish a steady state or a leak.

Keep the current library. The [smaller writer and inlined read](../split/)
saved memory here, but the [earlier memory miss](../growth/) still
stands. These two orders have a single stock process per comparison.
They cannot replace the six rounds with two stock controls.

## Ordinary servers

All **3,456,000 measured GETs** on ordinary servers passed. Each row is
one process launch. Run 2 reverses the order. Memory is Linux proportional
set size (PSS) in MiB and excludes kernel socket buffers.

* **Quiet** is two seconds after group three with all 1,000 peers still
  connected. **Drained** follows a final verified GET per peer and
  closing all connections. **Empty** is another two seconds later.
* CPU is server / client microseconds per measured GET across the three
  groups. The p99 pair is for the last group only. Exchange starts at
  the write. Scheduled starts at the intended wave time, including
  client delay. Late counts waves whose last reply missed the next
  target across all three groups. The report prints each group's CPU,
  throughput and both latency measurements.

| Senders | Server | Run | Idle | Group 1 | Group 2 | Group 3 | Quiet | Drained | Empty | CPU µs/GET | Exchange / scheduled p99 ms | Late of 288 |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | Stock | 1 | 4.66 | 15.18 | 35.18 | 41.19 | 41.19 | 41.20 | 41.20 | 11.42 / 12.44 | 0.26 / 52.29 | 2 |
| 4 | Stock | 2 | 4.62 | 15.13 | 35.22 | 40.85 | 40.85 | 40.86 | 40.86 | 12.03 / 12.80 | 0.27 / 31.59 | 2 |
| 4 | Combined | 1 | 4.57 | 14.36 | 28.69 | 32.20 | 32.20 | 33.76 | 33.76 | 11.65 / 12.47 | 0.24 / 20.32 | 4 |
| 4 | Combined | 2 | 4.46 | 14.42 | 33.81 | 34.00 | 34.00 | 34.02 | 34.02 | 11.15 / 12.71 | 0.24 / 24.18 | 1 |
| 4 | nginx | 1 | 8.17 | 8.77 | 8.78 | 8.78 | 8.78 | 8.79 | 8.79 | 18.39 / 17.35 | 0.38 / 55.44 | 7 |
| 4 | nginx | 2 | 8.15 | 8.74 | 8.75 | 8.77 | 8.77 | 8.77 | 8.77 | 17.58 / 17.18 | 0.33 / 36.81 | 5 |
| 1,000 | Stock | 1 | 4.59 | 15.10 | 36.15 | 36.52 | 36.52 | 36.52 | 36.52 | 11.13 / 16.50 | 22.33 / 45.91 | 2 |
| 1,000 | Stock | 2 | 4.65 | 15.10 | 34.78 | 40.81 | 40.81 | 40.81 | 40.81 | 11.64 / 15.93 | 16.59 / 38.88 | 5 |
| 1,000 | Combined | 1 | 4.62 | 14.43 | 28.73 | 32.45 | 32.45 | 33.68 | 33.68 | 11.39 / 16.68 | 18.24 / 40.76 | 4 |
| 1,000 | Combined | 2 | 4.67 | 14.44 | 28.91 | 31.79 | 31.79 | 33.01 | 33.01 | 10.86 / 16.59 | 24.72 / 37.68 | 2 |
| 1,000 | nginx | 1 | 8.19 | 8.79 | 8.80 | 8.81 | 8.81 | 8.82 | 8.82 | 18.97 / 21.37 | 15.91 / 26.70 | 5 |
| 1,000 | nginx | 2 | 8.16 | 8.75 | 8.77 | 8.78 | 8.78 | 8.78 | 8.78 | 18.93 / 20.46 | 23.80 / 68.24 | 15 |

The combined build used less memory at the third group and after
drain in all four comparisons. Its CPU result reversed with launch
order at both sender counts. With 1,000 senders the first run cost
11.39 µs/GET against stock's 11.13. In reverse order it cost 10.86
against 11.64. At the fixed rate of about 20,000 GET/s these runs
give no peak speed ranking. We saw no shared CPU throttling during
the measured groups. The counters include setup, the final sweep
and trace handling, and exclude the extra pause after drain.

## What remains after collection?

Another **2,304,000 measured GETs** ran on separate diagnostic
processes. Each arrow shows the same measurement before and after
[two blocking Gen 2 collections](../../../counters.patch). The first
pair runs with 1,000 sockets connected. The second runs on the same
listener after drain and another two seconds. Only these probes invoke
the collector. Even the first empty reading here reflects the earlier
collection with sockets open.

Each column is in MiB. **Difference** subtracts the collected empty
heap estimate from the collected open estimate in the same process.

| Senders | Probe | Run | Open PSS | Empty PSS | Open managed | Empty managed | Difference |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | Stock | 1 | 38.71 → 11.38 | 11.38 → 6.76 | 33.48 → 3.05 | 4.38 → 1.62 | 1.43 |
| 4 | Stock | 2 | 39.07 → 7.99 | 9.00 → 6.94 | 33.73 → 3.08 | 4.43 → 1.66 | 1.43 |
| 4 | Combined | 1 | 31.93 → 7.58 | 8.64 → 6.73 | 25.90 → 2.97 | 4.22 → 1.60 | 1.36 |
| 4 | Combined | 2 | 31.94 → 10.22 | 10.34 → 9.08 | 26.00 → 2.95 | 4.27 → 1.66 | 1.29 |
| 1,000 | Stock | 1 | 37.22 → 7.95 | 8.79 → 6.53 | 26.88 → 3.06 | 4.36 → 1.64 | 1.42 |
| 1,000 | Stock | 2 | 39.60 → 10.79 | 10.80 → 6.73 | 34.51 → 3.06 | 4.41 → 1.62 | 1.44 |
| 1,000 | Combined | 1 | 37.80 → 9.08 | 9.08 → 7.76 | 17.70 → 2.98 | 4.17 → 1.62 | 1.36 |
| 1,000 | Combined | 2 | 37.96 → 10.61 | 10.61 → 6.39 | 15.16 → 3.01 | 4.25 → 1.65 | 1.36 |

For example, in run 1 with 1,000 senders the combined probe held
37.80 MiB before collection, above stock's 37.22. Its collected
process memory was also higher, both with 1,000 peers and after
draining. The ordinary measurements went the other way.

With 1,000 peers, the collected managed estimate was **2.95–3.08 MiB**.
With none it was **1.60–1.66 MiB**. That difference includes the
final sweep, elapsed time and pending cleanup. Zero established sockets
does not establish that every task has finished. The empty listener
still has 1,024 slots. See the [separate accept study](../../../accepts/)
for what that costs in a JIT process.

Across all eight probes, Gen 2 counts went from 0 to 2 with the peers
open and from 2 to 4 after drain. No full collection occurred naturally
in these runs. Total allocated bytes per measured GET ranged from
408.32 to 413.13 on stock and 304.62 to 307.16 on combined across the
12 groups per build. A lower allocation rate helps explain why we
tested this change. It cannot tell us which objects remained live.

`GC.GetTotalMemory(false)` estimates managed bytes and can include
unreachable objects. The process figure includes resident heap pages,
code, stacks and other memory. Adding these two figures would count
some pages twice. The probes demonstrate that collection can release
pages. They give no deadline for automatic recovery. Forcing a full
collection in the library would pause unrelated requests.
## What did we run?

The [runner](run.py) uses the previous [three-group harness](../../paced/retained/)
with the [1 KiB driver and payload](../growth/). Stock and combined
are the same Native AOT executables as the [four-build comparison](../split/).
The captures call the combined build `inline`. It inlines the first
read and starts the response writer at 256 bytes. Both C# builds use
a zero-byte read before renting input and return buffers if that wait
suspends. The [lease audit](../growth/#how-we-checked-the-boundary)
checks returns in separate builds.

Each process served three successive groups of 1,000 new connections.
Each connection made a warmup GET, 96 measured GETs and one final GET
on the same socket. The driver checked all 1,024 response bytes each
time. Each group had four senders rotating across the sockets or 1,000
senders with one socket each. The Go client ran on CPU 4 and the servers
on CPUs 0–3 with a shared quota of four CPUs. nginx used a file and
four workers. The C# store used a buffered value in memory.

1. Check 1,000 server-side connections after warmup and after the 96
   waves. In group three, keep those sockets open and quiet for two
   seconds. Sample again. Only the probes force collection.
2. Check one last GET per peer and close the sockets. Sample when only
   the listener remains. The first two groups end here.
3. After group three, pause another two seconds and check zero
   established peers again. Only the probes collect again. The pause
   is a minimum. There is also time for the driver to finish and the
   harness to summarize the trace.

The [report](report.py) verifies the eight artifacts against the earlier
1 KiB manifests. It checks the original group order and the additional
empty checkpoints, including monotone counters and two more Gen 2
collections. [Tests](test_report.py) change the client, payload,
socket count, collection counts and pause, among other controls.
[Lean](../../paced/Waves.lean) checks the arithmetic for all 5,760
wave decisions. The driver, process identity, clocks, socket counts
and runtime counters remain trusted. Codex reviewer
`admission_gap_reviewer` independently checked the manifests and
recomputed the results from the same captures. The archive contains wave times
and latency summaries. Those summaries cannot recover individual GETs.

## Reproduce

From the repository root, replay the archive and run the controls.

```bash
source env.sh
m=bench.deployment.footprint.first_fill
j=$m.writer.repeated
python -B -m "$j.report"
python -B -m unittest "$j.test_report" "$m.paced.retained.test_report"
```

For a fresh measurement, complete the [1 KiB run](../growth/#reproduce)
and keep its directory in `$large`. Reserve the machine. Use a separate
loopback namespace when available. This host denied namespace creation,
so the harness used the repository's fixed-port lock.

```bash
set -e
export DOTNET_PROCESSOR_COUNT=4
repeated=$(mktemp -d)
taskset -c 0-3 python -B -m "$j.run" "$large" "$repeated"
python -B -m "$j.report" "$repeated" "$large" --live
```
