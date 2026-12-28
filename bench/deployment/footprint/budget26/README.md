# Can a Native AOT store approach its collected footprint under load?

[GC experiment #376](https://github.com/davidfowl/wirelab/issues/376) · [Default benchmark #377](https://github.com/davidfowl/wirelab/issues/377) · [Application experiment #378](https://github.com/davidfowl/wirelab/issues/378) · [Replay](report.py)

**The combined trial reached 8.94–8.95 MiB without forcing a GC.**
It passed the throughput, CPU and latency checks in synchronized
bursts. At four senders it missed throughput and median latency.
Native AOT is the new default in the deployment benchmark. Keep
the shipping server and GC policy unchanged.

The [7–9 MiB reference](../) came from separate Native AOT probes
after two forced full collections. In this study the server never
receives a collection command. End memory is the Linux proportional
set size (PSS) of the server at the last reply with 1,000 connections
still open. It excludes the client and kernel socket memory. These are
snapshots. A lower endpoint does not imply a lower peak.

The [paced 1 KiB comparison](paced/) repeated the combined 2 MiB
setting against four-worker nginx. The C# store finished within
136–243 KiB of nginx in all 12 comparisons, always above it.
Both workloads missed latency targets.

[Replacing all 1,000 peers twice](factors/) raised the combined
store from 8.82 to 15.05 MiB. The new study separates application,
library and collector effects and repeats the one setting that passed
initially. The fresh comparison missed both latency targets for
scheduled p99.

## What fills the smallest measured footprint?

With 1,000 connections, **the experimental build used less anonymous
memory than nginx in all 12 paced comparisons**. It still had higher
end PSS in all 12. File-backed pages more than offset the saving.
This narrows the next question to which files stay resident and which
pages are shared. The counters cannot attribute that cost to a particular
library or to the runtime.

For each [paced trial](paced/trials.jsonl), subtract the four-worker
nginx process group from the combined C# experiment in the same batch.
The table uses KiB. Sort the six gaps by total PSS and average the
middle two. Keep the components from those same batches. The small
remainder is consistent with per-process rounding of Linux counters.
The totals alone do not establish its cause.

| Senders | Batches | Total gap | Anonymous | File-backed | Shared memory | Unattributed |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 4 | 6, 3 | +199.5 | −1,379 | +1,587 | 0 | −8.5 |
| 1,000 | 6, 2 | +180 | −1,385 | +1,572 | 0 | −7 |

The [paced experiment](paced/) changed the application, the library
and the Gen 0 budget. Scheduled p99 rose 18.86% against the two C#
controls at 1,000 senders. With the [shipping application and defaults](../idle/prompt/)
the total gap was 7.12 MiB and anonymous memory was higher than nginx.
The smaller experiment cannot stand in for the shipping result.

The [turnover trial](factors/trials.jsonl) used three successive groups
of 1,000 peers. Among eight configurations, the lowest median changed
hands twice. Each row uses the two middle launches of four, ranked by
total PSS, breaking ties by batch. All amounts are KiB. Shared memory
was zero for these samples.

| Checkpoint | Lowest median | Batches | Total | Anonymous | File-backed |
| --- | --- | --- | ---: | ---: | ---: |
| First group | combined2 | 1, 3 | 9,034 | 6,528 | 2,506 |
| Second group | projected2 | 1, 3 | 13,548 | 11,044 | 2,504 |
| Third group | stock2 | 2, 4 | 14,668 | 12,128 | 2,540 |
| After drain | stock2 | 2, 4 | 14,300 | 11,756 | 2,544 |

All three used a 2 MiB Gen 0 budget. The combined changes missed
scheduled p99 by 27.62%. The application-only and stock variants with
that budget missed timed CPU by 8.70% and 1.67% respectively in the
[original comparison](factors/#what-passed-the-first-comparison).
These are the smallest medians in that test at each checkpoint.
They establish neither a runtime minimum nor a safe peak memory budget.
Anonymous pages can include stacks, native data and GC segments.
Only the separate probes recorded GC activity.

Replay the [page accounting](pages.py) and its controls from the root.
The report reuses both studies’ checks on identities, workload and
memory counters and excludes the instrumented launches from the totals.

```bash
python -B -m bench.deployment.footprint.budget26.pages
python -B -m unittest bench.deployment.footprint.budget26.test_pages
```

## Native AOT versus shared JIT

[Eight alternating pairs](compare.jsonl) used the new deployment
runner's `--profile compare`. One warmup request per client preceded
20 waves of 1,000 requests. Each row shows medians of eight launches.

| Deployment | Ready MiB | End MiB | CPU µs/GET | GET/s | Release p50 / p99 ms |
|---|---:|---:|---:|---:|---:|
| Shared JIT | 33.19 | 50.06 | 36.18 | 57,937 | 10.77 / 35.22 |
| Native AOT | 4.56 | 14.47 | 15.41 | 94,617 | 6.86 / 20.55 |

Native AOT used less end memory and server CPU in all eight pairs.
Elapsed time and release p99 each improved in seven of eight pairs.
These short runs can include JIT compilation. They do not measure
long-running JIT performance. Only the Native AOT publish uses
invariant globalization. The two builds use the same managed
Http11.dll input. The deployment benchmark now defaults to Native AOT.
Use `--profile full` for the historical eight-build schedule.
[A separate run without a profile flag](default.jsonl) confirmed eight
AOT launches and 160,000 checked timed GETs. Medians were 14.45 MiB
at end, 13.79 µs server CPU per GET, 96,528 GET/s and 17.74 ms
release p99. Both deployment schedules passed the functional checks
including 16 Lean histories per recorded deployment.

## What we changed

The [projected store](../projected_store/) uses the existing header
selection API for `if-none-match` and scans selected values with a
struct enumerator. A PUT owns its data and constructs a complete 200
response before publishing it. Unconditional GET and HEAD borrow that
response without mutation. Replacing a key publishes a new object.
This trades one additional response per retained value for fewer
allocations per read. The library still validates all fields and writes
connection-specific framing. No global cache or new application API.

The combined build also applies the [earlier read and writer trial](../first_fill/writer/).
The connection loop waits for the first read directly, saving one async
continuation on an idle wakeup. The response buffer starts smaller
and grows if required. Its placement rule preserves the opportunity
to write a head and body together. Only the combined variant changes
the library in an exported tree. The other Native AOT variants all
use byte-identical Http11.dll compiler input.

## Which GC settings merit a longer trial?

[Two orders of 40 waves](screen.jsonl), each wave releasing 1,000
checked GETs. Rows show medians of two ordinary launches. The final
column comes from a [separate instrumented launch](probe.jsonl).

| Build | End MiB | Server µs/GET | GET/s | Release p99 ms | B/GET |
|---|---:|---:|---:|---:|---:|
| AOT stock | 15.12 | 13.31 | 103,784 | 17.04 | 414.91 |
| Projected | 14.68 | 13.15 | 105,926 | 17.17 | 300.36 |
| Projected + 1 MiB GC regions | 15.97 | 12.73 | 102,152 | 15.81 | 300.49 |
| Projected + 1 MiB Gen0 maximum | 12.83 | 13.77 | 100,787 | 23.39 | 302.20 |
| Both 1 MiB settings on projected | 13.60 | 13.02 | 104,833 | 15.27 | 302.07 |
| Projected + 16 MiB heap limit | 12.42 | 12.88 | 109,420 | 14.04 | 302.62 |

* The [runtime's Gen0 budget](https://github.com/dotnet/dotnet/blob/d203efbcc95e6e682202de9bfe890a1bfd20a3f9/src/runtime/src/coreclr/gc/dynamic_tuning.cpp#L1652-L1742)
  controls how much allocation can occur before a young collection.
  The 1 MiB maximum cost throughput and latency in this screen. We
  took **2 MiB** forward to allow more work between collections while
  preserving capacity for live objects.
* [Region size](https://github.com/dotnet/dotnet/blob/d203efbcc95e6e682202de9bfe890a1bfd20a3f9/src/runtime/src/coreclr/gc/interface.cpp#L436-L507)
  alone showed no repeatable benefit. Combining both 1 MiB settings
  reached 12.19 MiB in one order and 15.00 MiB in the other.
* A hard heap limit budgets the whole managed heap. A single tiny
  value cannot represent the maximum request body, many stored keys
  or concurrent uploads. A 16 MiB limit could exhaust the available
  heap on legitimate traffic. It remains a diagnostic control. See
  the [earlier 32 MiB trial with connection churn](../residency/limit/).

## Confirmation under two workloads

[Decision recorded before timing](https://github.com/davidfowl/wirelab/issues/376).
Each series runs four rounds in balanced order. Each round has two
fresh stock processes with identical binaries and settings, plus the
candidate with the default GC policy and with a 2 MiB Gen0 maximum.
Compare each candidate with the mean of its own two controls within
each round, then take the median of four percentage changes. Require
lower PSS than both controls in all four rounds and no median increase
in CPU, p50, p99 or exchange p99, with no fall in median throughput.
Both workloads must pass. This rule screens changes on this host.
Four rounds cannot establish equivalence on other machines.

| Trial | Senders | End MiB | PSS change | Lower than both | CPU/GET | GET/s | p50 | p99 | Exchange p99 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Projected | 4 | 14.45 | −6.02% | 3/4 | −15.45% | +18.18% | −5.56% | −33.27% | −33.27% |
| Projected | Burst | 15.52 | −7.71% | 3/4 | +6.26% | +0.42% | −3.26% | +9.55% | +7.98% |
| Projected + 2 MiB | 4 | 11.03 | −31.71% | 4/4 | −8.78% | +6.94% | +3.17% | −16.96% | −16.96% |
| Projected + 2 MiB | Burst | 13.83 | −18.11% | 4/4 | +1.28% | −4.98% | +2.52% | −2.50% | −2.78% |
| Combined | 4 | 13.65 | −12.56% | 4/4 | −0.02% | −0.31% | +4.43% | −0.77% | −0.77% |
| Combined | Burst | 14.17 | −21.59% | 4/4 | −9.22% | +6.58% | −5.35% | −22.16% | −2.43% |
| Combined + 2 MiB | 4 | 8.94 | −42.59% | 4/4 | +5.33% | −5.29% | +5.78% | +0.62% | +0.62% |
| Combined + 2 MiB | Burst | 8.96 | −50.37% | 4/4 | −9.26% | +6.56% | −7.57% | −28.38% | −21.26% |

[Projected trials](confirm.jsonl) · [Combined trials](follow.jsonl).
All percentages compare with stock. The budget rows include the changes
to the application or library. They cannot isolate the GC effect alone.
For example, at four senders in the combined series, median end memory
was 15.74 and 15.08 MiB in the two stock arms, 13.65 MiB after the
code changes and 8.94 MiB after also applying the Gen0 maximum.
One stock burst run reached 83.43 ms release p99. Even identical builds
varied substantially. We kept the outlier.

### Allocation per GET

[Application probes](diagnostics.jsonl) · [Combined probes](combined-probe.jsonl) ·
[3 MiB probe](three-probe.jsonl). Two launches per cell in the table, measured
separately from performance decisions. Values in bytes, rounded.

| Build | Four senders | Burst |
|---|---:|---:|
| Stock | 411 / 409 | 412 / 412 |
| Projected | 299 / 297 | 299 / 301 |
| Projected + 2 MiB | 297 / 297 | 301 / 298 |
| Combined | 193 / 193 | 195 / 195 |
| Combined + 2 MiB | 193 / 192 | 196 / 194 |

The code changes more than halved transient allocation. Capping
Gen0 mainly changed collection frequency. The corresponding burst
probes with the combined build ended with four Gen0 collections
at default settings and eleven under the 2 MiB maximum, including
warmup. The separate 3 MiB probe measured 192 and 197 B/GET
for four senders and bursts respectively.

## Does the 9 MiB measurement last?

A [fresh series](sampled.jsonl) repeated the combined 2 MiB setting
and tested a 3 MiB alternative. This time the driver also read PSS
after each 50 ms wait for client completion. The sampled high is the
largest of the warm, intermediate and end samples. Brief peaks may
fall between readings. We also required that high to be below both
stock controls in all four rounds.

| Workload | Variant | End MiB | Sampled high range MiB | CPU µs/GET | GET/s | p50 µs | p99 µs |
|---|---|---:|---:|---:|---:|---:|---:|
| Burst | Stock | 17.46 | 16.55–17.83 | 12.47 | 109,412 | 6,136 | 18,999 |
| Burst | Stock repeat | 16.53 | 15.04–19.53 | 12.65 | 109,587 | 6,284 | 14,769 |
| Burst | Combined + 2 MiB | 8.95 | 8.87–9.27 | 11.66 | 110,311 | 6,012 | 15,579 |
| Burst | Combined + 3 MiB | 10.61 | 10.57–10.67 | 11.52 | 114,380 | 5,992 | 13,384 |
| Four | Stock | 15.79 | 14.49–19.50 | 17.50 | 39,532 | 59.80 | 656.10 |
| Four | Stock repeat | 15.54 | 14.43–15.71 | 15.34 | 44,963 | 59.35 | 483.95 |
| Four | Combined + 2 MiB | 8.94 | 8.93–8.97 | 16.80 | 41,668 | 62.45 | 552.80 |
| Four | Combined + 3 MiB | 10.65 | 10.61–10.69 | 15.51 | 44,101 | 60.45 | 556.60 |

The table gives medians except for the range of sampled highs.
The following decisions use the within-round calculation above.
The median of changes can differ from a ratio of column medians.

| Workload | Gen0 max | End PSS | CPU/GET | GET/s | p50 | p99 | Exchange p99 | Result |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| Burst | 2 MiB | −46.76% | −7.65% | +1.45% | −3.20% | −6.51% | −8.12% | Pass |
| Burst | 3 MiB | −36.50% | −7.21% | +4.85% | −4.54% | −23.11% | −7.15% | Pass |
| Four | 2 MiB | −42.93% | −2.91% | −0.41% | +1.41% | −11.27% | −11.27% | Miss |
| Four | 3 MiB | −31.93% | −9.15% | +4.95% | +1.03% | −13.17% | −13.17% | Miss |

Every candidate beat both controls on both memory checks. The 2 MiB
setting passed the burst criteria in both series. At four senders,
throughput and p50 missed twice. With 3 MiB, p50 still missed. These
small misses could be noise. The experiment does not establish that
latency is unchanged. One four-sender stock run spent 47.92 µs per
GET. Keep the settings experimental and repeat with dedicated server
and client CPUs, connection churn, varied payloads and paced arrivals
before choosing a deployment policy.

## How to read the numbers

* Burst uses the [checked wave client](../../../scale/active/main.go).
  One warmup GET per socket precedes 96 waves of 1,000. The next wave
  waits for the last response in the current wave. Release latency
  includes client dispatch. Exchange latency begins at the write.
  These runs measure closed-loop throughput. They cannot show delays
  relative to a fixed arrival schedule.
* Four uses [four senders](../../smallest/client.py) circulating
  through 1,000 sockets. It warms up with 150,000 GETs, then measures
  40,000 more. Latency covers one exchange. CPU uses the server's
  process clock across all threads. Each workload checks status,
  length and the three bytes of every reply. The server uses 1,024
  slots. The driver checks all 1,000 established sockets at warmup
  and completion. It rejects a redial in the timed four-sender run.
* Probe builds use the [counter loop](../counters.patch). Only
  `sample` is sent. Allocation is the change in total process
  allocations over the timed GET count, including background work.
  The driver keeps settings on the server process and checks
  `GC.GetConfigurationVariables()` in probe runs. Heap limits also
  have to agree with `TotalAvailableMemoryBytes`. The runtime reported
  12 GiB available by default. All probe builds confirmed server GC
  and four logical processors. The replay requires matching hashes
  for unchanged libraries and identical binaries between settings.
* Linux x64 on shared CPUs 0–3, .NET SDK 11.0.101, runtime 11.0.1,
  Go 1.27.5. Shared-host variation was substantial. The original
  launch script initially selected a different port from the shared
  readiness check. It timed out before measuring anything. The
  driver now imports the shared port. The host denied network
  namespaces, so runs used loopback with exclusive ports and a
  shared timing lock.
* [Functional checks](control.py) covered stored value replacement,
  conditional headers, pipelining, trailers, Continue, status and length
  boundaries. All three ordinary Native AOT builds passed the existing
  535 EOF cases apiece. The [existing check](../first_fill/checked/) for
  the inlined read also passed EOFIL, HeadEOF and HeadPaths using
  the exact managed inputs to the stock and combined publishes.
  An initial attempt lacked the matching PDBs for variable names.
  Restoring the matching symbols fixed the check. These proofs cover
  the checked IL under the helper's assumptions. They do not verify
  the native code generator or the entire HTTP implementation.

## Reproduce

Replay the archives without a runtime or server.

```bash
m=bench.deployment.footprint.budget26
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
python -B -m bench.deployment.report bench/deployment/footprint/budget26/compare.jsonl
```

For fresh measurements, use an isolated Linux x64 host, with no
runtime overrides and all required .NET Native AOT packs. Build
from the repository root. The script exports [1e3bb3f8](https://github.com/davidfowl/wirelab/commit/1e3bb3f810a590e56a7f402f197520c4536a6214)
in private directories. Do not run other timing jobs concurrently.

```bash
set -eu
source env.sh
umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
out=$(mktemp -d)
m=bench.deployment.footprint.budget26
for variant in stock projected combined; do
    bash bench/deployment/footprint/budget26/build.sh "$out" "$variant"
done
ln -s stock-ordinary/app "$out/native"
taskset -c 0-3 python -B -m bench.deployment.run "$out" "$out/default.jsonl"
taskset -c 0-3 python -B -m bench.deployment.check "$out" "$out/default.jsonl"
taskset -c 0-3 python -B -m bench.deployment.run "$out" "$out/compare.jsonl" --profile compare
taskset -c 0-3 python -B -m bench.deployment.check "$out" "$out/compare.jsonl"
taskset -c 0-3 python -B -m "$m.control" "$out"
for stage in probe screen confirm diagnostics follow combined-probe sampled three-probe; do
    taskset -c 0-3 python -B -m "$m.run" "$out" "$stage" > "$out/$stage.jsonl"
done
python -B -m "$m.report" "$out"
dotnet build verification/inspect -c Release --disable-build-servers
python -B -m bench.deployment.footprint.first_fill.checked.bridge \
    "$out/stock-ordinary/Http11.dll" "$out/combined-ordinary/Http11.dll"
```
