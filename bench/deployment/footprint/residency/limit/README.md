# What does a smaller GC heap budget cost?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Paired trials](trials.jsonl) · [Replay](report.py) · [Why change the budget?](../)

**The smaller heap budget passed the paired memory and CPU checks for
this workload.** Frequent reconnects made the largest difference.
Scheduled tail latency got worse with persistent clients. Keep the
library defaults. A deployment with a known small payload can test
a budget against its own peak workload and tail latency target.
See the [GC timing experiment](../pauses/) for the limits of attributing
individual missed deadlines to collections.

## Ordinary server results

All 4,312,000 GETs passed across 36 ordinary and eight diagnostic
launches, including warmup and final sweeps. Lean agreed with all
3,960 wave decisions and eight paired CPU and memory decisions.
We observed zero throttled periods during the group windows.

| Groups × 1,000 clients | Paired end PSS | Paired empty PSS | Lower than both at end / empty | Paced CPU | CPU with setup |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | −9.11% | −9.00% | 6/6 and 6/6 | −2.10% | −3.89% |
| 7 | −67.35% | −65.17% | 6/6 and 6/6 | −3.90% | −1.40% |

The next table gives medians of six launches. End PSS is the Linux
process reading after the final timed wave with peers connected.
Empty PSS follows the final verified sweep, drain and two seconds
without peers. Setup CPU includes the server's work from each client
launch through drain, excluding server startup and store seeding.

| Groups | Setting | End / empty MiB | Server µs/GET paced / with setup | Driver µs/paced GET | Paced GET/s |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | Stock | 15.88 / 16.08 | 13.86 / 15.08 | 19.39 | 20,138 |
| 1 | 32 MiB | 14.53 / 14.59 | 13.41 / 14.80 | 18.15 | 20,139 |
| 1 | Repeat | 16.17 / 16.23 | 12.28 / 13.58 | 17.14 | 20,154 |
| 7 | Stock | 39.47 / 39.47 | 15.12 / 23.47 | 17.19 | 21,046.5 |
| 7 | 32 MiB | 12.90 / 13.77 | 14.02 / 21.92 | 15.42 | 21,223 |
| 7 | Repeat | 39.54 / 39.54 | 13.64 / 21.33 | 16.02 | 21,114 |

The two defaults differed by up to 36.78% on paced CPU with persistent
clients. The limited run used 44.63% more than the paired default mean
in one round. The medians cannot establish a speedup. Short groups
start their first wave at time zero and can report over 20,000 GET/s
at this pace. These runs do not measure peak throughput.

## Why did scheduled p99 move?

Each timing ends when the driver has checked the reply, except
dispatch, which measures the delay from release to starting the write.
Exchange begins at that write. Release includes dispatch. Scheduled
begins at the intended wave time and includes late releases.
The p99 columns are medians for the last group. They describe different
percentiles of the same workload and cannot be added or subtracted.

| Groups | Setting | Dispatch p99 ms | Exchange p99 ms | Release p99 ms | Scheduled p99 ms | Late waves across all groups |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Stock | 31.34 | 31.07 | 85.49 | 88.28 | 17/576 |
| 1 | 32 MiB | 24.53 | 26.82 | 56.31 | 114.84 | 28/576 |
| 1 | Repeat | 23.67 | 22.25 | 56.21 | 68.42 | 10/576 |
| 7 | Stock | 16.07 | 15.53 | 23.42 | 24.11 | 10/504 |
| 7 | 32 MiB | 15.74 | 14.46 | 24.37 | 24.61 | 9/504 |
| 7 | Repeat | 16.45 | 16.12 | 21.61 | 21.65 | 5/504 |

Scheduled p99 with persistent clients was worse than both controls in
**five of six rounds**, up 59.87% paired. The seven-group change was
+5.34%, worse than both in one round. This comparison uses the same
within-round calculation as CPU. It is separate from the original
CPU and memory decision.

On the one-group limited runs, 17 of the 28 late waves took at most
50 ms from actual release to last reply. The driver waits for all
replies before releasing another wave. Earlier waves still in progress
accounted for 82.34% of total release lag. This can amplify a delay.
These observations cannot attribute the initial delay to the collector,
the server or the driver. No per-request GC timeline was captured.

## What changed in the diagnostic processes?

With seven groups both limited probes had 16 Gen 0, four Gen 1 and
two Gen 2 collections by the last quiet point, against 5 / 1 / 0 on
stock. These are cumulative counts before the test requests collection.
Last committed GC memory measured 9.63–9.89 MiB against 35.74–35.87 MiB.
Allocation was similar at 411–414 B per paced GET. Forced collection
left 3.06–3.11 MiB of managed data with peers open in both settings.
The large process difference accompanied a change in collection
frequency and committed memory with similar allocation and live estimates.

## Why 32 MiB?

The [late collection](../) found 36,664 KiB committed at the most
recent GC after seven groups of clients. The [earlier probes](../../first_fill/writer/reconnect/)
reported about 3 MiB of managed data after collection with clients
open. A 32 MiB limit sits below that committed high point and above
the live estimate. It tests whether collector policy can account for
a material part of the growth. It sets no limit on process PSS.

**This setting is only for these small GETs.** The [existing capacity
rule](../../../../../spec/CONNECTIONS.md#how-much-memory-does-a-server-need)
allows 512 KiB per connection plus twice the buffered-body budget
for the managed heap. At 1,024 slots and a 128 MiB body budget that
comes to 768 MiB, plus 80 MiB of process headroom and the application's
own needs. This benchmark exercises neither simultaneous large uploads
nor the full body budget.

## What stays the same?

Every ordinary launch runs the **same executable**. The limited child
receives `DOTNET_GCHeapHardLimit=0x2000000`. Two controls per round
use the inherited defaults. The driver never runs under the override.
The [diagnostic server](config.py) reports both GCHeapHardLimit and
TotalAvailableMemoryBytes at startup. Both read 12 GiB for the controls
on this machine and 32 MiB for the limited process. The diagnostic host
uses the same managed compiler input. Only it has a counter loop.

Each process returns 98,000 checked 1 KiB replies. A group opens
1,000 connections, verifies one warmup GET on each, runs a wave of
1,000 GETs every 50 ms, verifies a final sweep and drains. One group
uses 96 paced waves. Seven groups use 12 each. The two workloads
have different proportions of turnover, so compare settings within
one workload. Each runs all six orders of the three ordinary launches.

[Before timing](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8139696083)
we kept the existing gates. Compare the candidate with the mean of its
two controls in each round, then take the median of those six changes.
Require no median CPU increase and lower PSS than **both** controls
every round. Check paced CPU against end memory and CPU including setup
against empty memory. The paired [Lean decisions](../../conserve/Gates.lean)
check the recorded numbers. They assume accurate counters and equal work.

## Reproduce

Use the [same setup](../#reproduce) and CPU reservations. For fresh
measurements, start with the `pair` directory from that setup. The
build script copies the stock server, library and client unchanged.
It publishes a separate probe with the original compiler paths mapped
back so its managed library hash must match. The eight probe launches
use the [original schedule](../../first_fill/writer/reconnect/), collecting
with peers open and again two seconds after drain. Ordinary runs do
neither. Here we reserved loopback port 28739 without namespace
isolation because creating a namespace was denied.

```bash
set -eu
source env.sh
m=bench.deployment.footprint.residency.limit
python -B -m "$m.report"
python -B -m unittest "$m.test_report"

# Fresh runs using the pair directory described above
umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
out=$(mktemp -d)/limit
bash bench/deployment/footprint/residency/limit/build.sh "$pair" "$out"
python tools/netns.py taskset -c 0-3 python -B -m "$m.run" "$out"
python -B -m "$m.report" "$out"
```
