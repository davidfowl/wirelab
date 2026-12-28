# Same 98,000 GETs, different numbers of connections

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Raw observations](trials.jsonl) · [Replay](report.py) · [Idle EOF experiment](idle/)

**Replacing the first 1,000 clients once almost doubled process memory.**
The [previous comparison](../repeated/) increased both request count
and connection count. Here every launch served exactly 98,000 GETs,
including warmups and final sweeps.

| Groups × 1,000 | Paced GETs | End PSS, MiB | Empty PSS, MiB | Allocated, MiB | Collected heap open / empty, MiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 96,000 | 16.41–16.43 | 16.42–16.55 | 40.45–40.49 | 3.01–3.04 / 1.59–1.62 |
| 2 | 94,000 | 30.89–31.26 | 32.18–32.59 | 43.66–43.73 | 3.04–3.06 / 1.62–1.64 |
| 7 | 84,000 | 39.36–40.13 | 39.40–40.14 | 59.86–59.97 | 3.06–3.10 / 1.64–1.68 |

Each range spans two orders. PSS is Linux proportional set size of the
ordinary .NET 11 Native AOT process, excluding kernel buffers. **End**
is just after the last paced wave. **Empty** follows two quiet seconds,
a final checked GET on each socket, drain to zero and two more seconds.

The last two columns use **separate diagnostic builds**. Allocation is the
process counter increase from before seeding the store to the last quiet
point before forcing GC. It includes prior groups' final sweeps and omits
the last 1,000 GETs in each launch. One more group added about 3.2 MiB
of allocations. The probes counted six Gen 0 collections for one group
and five for two or seven, one Gen 1 and zero Gen 2 before the forced
collections. After two forced collections at each checkpoint the heap
estimates stayed close. The extra PSS cannot be attributed to still-live
requests from these counters alone.

## What did the extra connections cost?

| Groups | Order | All server µs/GET | Paced server / client µs/GET | Last group p99 ms dispatch / exchange / scheduled | Late waves |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 | 13.50 | 12.25 / 18.05 | 13.11 / 14.37 / 22.96 | 0 |
| 1 | 2 | 15.39 | 14.34 / 18.80 | 44.18 / 37.34 / 93.88 | 5 |
| 2 | 1 | 14.48 | 12.19 / 15.73 | 10.92 / 18.10 / 22.60 | 0 |
| 2 | 2 | 17.74 | 15.65 / 19.45 | 42.40 / 74.34 / 151.30 | 6 |
| 7 | 1 | 19.40 | 13.07 / 14.79 | 19.70 / 18.84 / 27.37 | 0 |
| 7 | 2 | 22.18 | 14.96 / 16.72 | 13.86 / 12.88 / 23.44 | 4 |

All-server CPU sums the process clocks across each group from before
client startup through drain and trace processing. It excludes server
startup and store seeding. Paced CPU covers only measured waves. Dispatch
starts at actual release, exchange at the request write, and scheduled
latency at the intended wave time. The percentiles are independent.
The last column counts waves across all groups missing a 50 ms target.

More connections also mean more warmups, client launches, final sweeps
and gaps. This tests the cost of turnover under this driver. It cannot
isolate socket allocation from these other effects or establish a leak.
The [idle EOF trial](idle/) changes the ordinary disconnect path while
holding each schedule fixed.

## Reproduce

Use the [same eight artifacts](../growth/#reproduce) as the previous run.
The C# server sources at e97c1911 and 90329ad4 match. Launch one process
per row with 1,024 slots. Every group has 1,000 senders, a checked warmup,
96, 47 or 12 paced GETs per socket and a final verified reuse of every
socket. The driver checks all 1,024 response bytes. The [same host and
client checks](../repeated/#reproduce) cover drain, process identity,
affinity and two forced collections per diagnostic checkpoint.

All 1,176,000 GETs passed, including 1,096,000 paced GETs. Lean agreed
with the 1,096 wave decisions. No cgroup throttling was recorded across
groups. The [tests](test_report.py) check launch order, counts, timing
and consistency. The live driver, process clocks and counters are trusted.

From the repository root, replay the data or capture a fresh run on a
reserved Linux host. The original run used the fixed-port lock.

```bash
source env.sh
z=bench.deployment.footprint.first_fill.writer.reconnect
python -B -m "$z.report"
python -B -m unittest "$z.test_report"
# With the 1 KiB run directory in $large
export DOTNET_PROCESSOR_COUNT=4
turn=$(mktemp -d)
taskset -c 0-3 python -B -m "$z.run" "$large" "$turn"
python -B -m "$z.report" "$turn" "$large"
```
