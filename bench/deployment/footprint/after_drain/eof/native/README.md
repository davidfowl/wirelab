# What does skipping a redundant drain save on Native AOT?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Experiment](../skip.patch) · [Measurements](confirm.jsonl) · [Replay](report.py) ·
[3 MiB budget on stock](../../../budget26/factors/stock3/)

**Keep the current C# library.** Skipping the second drain after confirmed
EOF reduced server CPU during disconnect in 11 of 12 comparisons against
the mean of two stock processes. It beat both controls in only five.
After two rounds of replacement, the experimental server used more memory
with 1,000 sockets open and again with no sockets. Both workloads failed
the [original criteria](../../../budget26/factors/#what-passed-the-first-comparison).

## Where did the saving go?

Each row gives the median of six rounds for each build. For the paired
change, first compare the patch with the mean of the two stock runs
**in the same round**, then take the median of those six changes.
That calculation can differ in sign from comparing column medians.

| Senders | Measure | Stock | Patch | Stock again | Paired change |
| ---: | --- | ---: | ---: | ---: | ---: |
| 4 | Close CPU µs/socket | 29.620 | 24.742 | 24.410 | −10.09% |
| 4 | Timed CPU µs/GET | 13.079 | 12.735 | 12.549 | −3.12% |
| 4 | Whole CPU µs/GET | 20.105 | 19.844 | 18.736 | +0.43% |
| 4 | Final open PSS MiB | 23.161 | 23.781 | 23.127 | +1.51% |
| 4 | Empty PSS MiB | 23.170 | 23.834 | 23.145 | +1.58% |
| 1,000 | Close CPU µs/socket | 29.843 | 25.236 | 27.215 | −9.68% |
| 1,000 | Timed CPU µs/GET | 14.724 | 14.324 | 14.714 | −3.54% |
| 1,000 | Whole CPU µs/GET | 20.742 | 19.973 | 20.120 | −4.07% |
| 1,000 | Final open PSS MiB | 23.163 | 23.647 | 23.211 | +2.07% |
| 1,000 | Empty PSS MiB | 23.177 | 23.650 | 23.217 | +2.06% |

Open and empty PSS each had to beat both controls in every round.
They did so in zero rounds with four senders and one with 1,000.
PSS is the process share of resident pages and excludes kernel socket
memory. Empty is sampled at least 250 ms after the last drain.

### Fewer allocations can coexist with more committed pages

Eight [separate probe processes](probe.jsonl) ran the same schedule
twice per width in opposite build orders. The library IL matched the
ordinary runs. The application sampled public GC counters. These
measurements include counter overhead and incidental server work.

| Senders | Round | Allocated B/socket during release, stock → patch | Last GC committed MiB, stock → patch |
| ---: | ---: | ---: | ---: |
| 4 | 1 | 936 → 787 | 19.37 → 19.93 |
| 4 | 2 | 925 → 775 | 19.55 → 20.12 |
| 1,000 | 1 | 912 → 769 | 19.37 → 20.24 |
| 1,000 | 2 | 912 → 778 | 19.18 → 19.93 |

Over the entire run, including the seed PUT and 18 GETs per connection,
the patch allocated 94–216 fewer bytes per socket. All probes ended at
four Gen 0, one Gen 1 and zero Gen 2 collections. The fourth Gen 0
collection happened during the third timed group, before the final
close. At that collection the patch reported 0.56–0.88 MiB more
committed memory. Its final `GC.GetTotalMemory(false)` estimate was lower
in all four pairs. That estimate includes uncollected garbage. Neither
counter establishes the live object set or explains the PSS difference.
The [turnover sweep](turnover/) found lower open PSS before that
collection and higher open PSS just after it. Longer runs went both ways.

### How much latency came before the write?

Median final-group p99 in milliseconds across six rounds. Dispatch
runs from release to starting the write, exchange from starting the
write through checking the reply, scheduled from the original due
time to that check. Ranks can refer to different requests. The last
column counts all groups against their 50 ms deadlines.

| Senders | Build | Dispatch | Exchange | Scheduled | Late GETs / 288,000 |
| ---: | --- | ---: | ---: | ---: | ---: |
| 4 | Stock | 25.30 | 0.30 | 25.82 | 5,445 |
| 4 | Patch | 25.33 | 0.25 | 26.00 | 2,972 |
| 4 | Stock again | 20.01 | 0.23 | 20.76 | 3,552 |
| 1,000 | Stock | 23.48 | 19.74 | 31.63 | 11,462 |
| 1,000 | Patch | 15.14 | 14.45 | 21.90 | 10,731 |
| 1,000 | Stock again | 13.21 | 13.54 | 20.50 | 7,572 |

With four senders the paired final exchange p99 rose 0.80%, another
miss. All final paced rates were near 21,000 GET/s. These rates include
15 scheduled gaps and cannot establish peak throughput. Stock whole CPU
differed by up to 24.44% within a round. The two stock runs also disagree
widely on scheduled latency. No speed ranking follows from these runs.

## How do we time closing a connection?

The earlier [diagnostic build](../) found 144 allocated bytes per close
in one synchronous part of the drain. There are two reasons that saving
might never show up in a deployment. A collector can reuse the same pages
for later allocations. And when a socket serves many requests, the cost
of one close is a small part of the total.

The timed request loop ends before the first connection closes. We added
a [second barrier](barrier.patch) so even the final reuse checks finish
before the observer starts the separate close clock.

```text
Four workers open 1,000 sockets and check one warmup GET on each
  → release 16 waves of 1,000 GETs at 50 ms intervals
  → sample open PSS
  → check another GET on each original socket with four workers
  → wait for the observer to count 1,000 established sockets
  → start close clock → release driver → close sockets in sequence
  → wait for driver exit and zero peers → sample PSS → stop close clock
```

Each process repeats this three times with a fresh group of sockets.
CPU is process time over all server threads, including kernel time.
The close window includes any background server work while the driver
exits and the observer samples memory. It can miss work after the last
descriptor disappears. Its elapsed time includes polling, so we do not
use it to estimate individual close latency.

* Close CPU divides the sum of the three release windows by 3,000.
* Timed CPU covers 48,000 GETs. It excludes warmup, final reuse and close.
* Whole-run CPU includes all three groups, 54,000 GETs, turnover and
  observer gaps. It excludes process startup, the seed PUT and the last
  quiet wait. These windows overlap. Never add them together.

Both executables use the same store IL and GC settings. The only source
difference is the HTTP library patch. No counters or forced collections
run in either server. The [earlier traces](../trials.jsonl) establish
branch counts only on the instrumented JIT builds.

## Checks

The six permutations of stock, patch and stock again were each run
at both sender widths. All 1,944,000 ordinary GETs passed across 36
processes. Of those, 1,728,000 were timed. No throttled periods were
recorded in ordinary groups. Each build separately passed 535 existing
EOF cases, 45 field and reuse GETs, 64 GETs with both shutdown orders
and the store checks including replacement during a read.

Including the probes, Lean replayed 2,112 wave deadlines and 132 group
miss counts. Vigil judged 1,980 adjacent wave pairs. A correct accounting
can include late replies. These checks do not prove the cause of a delay.
The ordinary builds record no internal drain events.

## Reproduce

Linux x64, SDK 11.0.101, runtime 11.0.1, Go 1.27.5. Run at repository
root with Blood and Lean available. This machine had CPUs 0–4 and four
CPUs of shared quota. The server ran on 0–3. The driver ran on CPU 4
with GOMAXPROCS=1. The namespace launcher was unavailable here, so
the loopback tests used the shared port locks.

```bash
set -e
source env.sh
m=bench.deployment.footprint.after_drain.eof.native
d=bench/deployment/footprint/after_drain/eof/native
bash scripts/ci/vigil.sh
python -B -m "$m.report"
python -B -m unittest "$m.test_report"

umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
out=$(mktemp -d)
bash "$d/build.sh" "$out"
bash "$d/build.sh" "$out" probe
bash "$d/client.sh" "$out"
taskset -c 0-3 python -B -m "$m.capture" "$out"
taskset -c 0-3 python -B -m "$m.capture" "$out" probe
python -B -m "$m.report" "$out"
taskset -c 0-3 python -B -m "$m.check" "$out"
```
