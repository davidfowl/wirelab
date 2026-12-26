# Blood message storage

The [native probe](probe.blood.in) compares `d3f4dc5` with the complete
#237 Blood candidate, including the pipeline change. It uses the same
input bytes on both builds. For a run with a different set of changes,
check the source trees supplied to the runner before comparing results.

| Work per iteration | Allocations before → after | Allocated bytes before → after | Median process CPU ns/op before → after |
|---|---:|---:|---:|
| Parse GET /index.html and Host | 8 → 7 | 768 → 616 | 427 → 345 |
| Same GET plus 32 X-Trace fields | 76 → 75 | 13,088 → 11,400 | 5,380 → 5,168 |
| Collect 32 reply fields | 68 → 68 | 8,480 → 6,944 | 3,846 → 2,804 |
| Preflight 16 GETs into 752 bytes | 6 → 1 | 2,096 → 1,032 | 1,989 → 2,027 |

Moving the parsed authority saves a second allocation. Field names and
values remain independently owned, with their lengths known before
allocation. The pipeline now appends straight into the unpublished batch.
Its initial 64 bytes per request covered these heads. Longer heads can
still grow the buffer. The CPU median for preflight rose slightly despite
the allocation reduction. The [individual observations](cpu.json) overlap
on this shared host. These runs do not establish a throughput change.

[run.py](run.py) copies each package into a temporary directory, extracts
its authority handoff and pipeline preflight loop, and calls the actual
start-line and field parsers. It supplies the default body limit and a
fixed authority in place of a live connection. Request construction for
the pipeline is outside the timed loop. The four checksums cover lengths
or counts. The separate `message` tests check field contents, occurrences,
trailer separation and cumulative pipeline limits.

[Baseline](baseline.jsonl) and [candidate](candidate.jsonl) are Blood
0.0.19 native benchmark snapshots on Linux x86-64, 15 samples per case.
Allocation counts and heap bytes come from the benchmark counters.
Elapsed samples include scheduling delays. Peak RSS includes the build
environment and cannot identify message storage. [cpu.py](cpu.py) uses
the same probes with fixed iteration counts. It alternates launch order
across eight pairs, recording child user plus system time including
process startup and teardown. Neither probe measures socket I/O or
application work.

From the candidate repository, with a baseline checkout beside it,
choose a fresh output directory.

```sh
source env.sh
probe=bench/representations/blood
python -B "$probe/run.py" ../wirelab-rep-base ../scratch/blood-messages
python -B "$probe/cpu.py" ../wirelab-rep-base ../scratch/blood-messages/cpu.json
(cd src/blood && blood test -k "message ")
```
