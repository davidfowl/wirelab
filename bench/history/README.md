[Performance experiments](../README.md) / [Seven server applications](../servers)

# How fast was each HTTP/1.1 server?

[Compare runs](RESULTS.md) · [Download the medians](summary.csv) · [Inspect raw captures](runs)

Each row in the comparison answers one question. How many **validated GETs** could these builds complete per second, with this number of clients and this warmup? Compare the rows within a run before comparing different commits. The fastest server changes across the saved trials.

## Did sharing the fixture session change the public store?

[#323](https://github.com/davidfowl/wirelab/issues/323) changed where
ordinary echo and health requests run. The public stores still handle
`GET /control/links` with their own applications. They never select a
fixture route. This check measures the public path after the refactor.

We ran [one](runs/323-before-1/trials.csv) then
[four clients](runs/323-before-4/trials.csv) at
[839dbb47](https://github.com/davidfowl/wirelab/tree/839dbb47),
then [four](runs/323-after-4/trials.csv) and
[one](runs/323-after-1/trials.csv) at
[5b24ae3b](https://github.com/davidfowl/wirelab/tree/5b24ae3b).
Each cell compares medians of three trials. Each server ran first,
second and third once per load. We checked 200,192 warmup and 32,768
measured responses per launch, 1,179,648 measured across 36 launches.
Peak RSS is the median of process peaks. The p99 column is the median
of the three trial percentiles.

| Clients | Store | GET/s | Server CPU µs/GET | Peak RSS MiB | p99 µs |
|---:|---|---:|---:|---:|---:|
| 1 | C# | 24,172 → 24,005 | 17.21 → 19.46 | 60.27 → 60.02 | 195 → 186 |
| 1 | Blood | 26,409 → 24,378 | 16.26 → 18.12 | 2.76 → 2.73 | 132 → 122 |
| 1 | Rattle | 25,934 → 25,958 | 14.87 → 15.17 | 1.20 → 1.21 | 131 → 125 |
| 4 | C# | 49,639 → 19,699 | 15.90 → 68.64 | 60.74 → 61.50 | 289 → 477 |
| 4 | Blood | 45,378 → 54,102 | 14.49 → 15.97 | 2.76 → 2.73 | 361 → 257 |
| 4 | Rattle | 31,019 → 48,696 | 20.36 → 20.10 | 1.51 → 1.52 | 451 → 282 |

**The unchanged control moved.** The C# store and library had identical
hashes in all four manifests. Within the second four-client run alone
its throughput ranged from 18,662 to 63,254 GET/s and server CPU from
15.66 to 77.07 µs/GET. The shared host had a four-CPU quota. Contention,
runtime warmup and scheduling remain possible explanations. These rows
cannot establish a speedup, a regression or performance equivalence.

Repeat [the capture procedure](#add-a-run) at both revisions with
`--trials 3 --warmup 3128 --rounds 512` for each of `--lanes 1` and
`--lanes 4`. Use fresh IDs. The manifests retain artifact hashes,
runtime versions and CPU quota counters. The original pairs can be
checked from the repository root.

```sh
python -B -m bench.history.report --pair 323-before-1 323-before-4
python -B -m bench.history.report --pair 323-after-1 323-after-4
```

## Does every GET exercise the same application work?

The three [store applications](../../comparison/boundary/#which-application-does-the-benchmark-time)
now answer `GET /control/links` before accessing storage. The route reads
no keys. At [3918a5ad](https://github.com/davidfowl/wirelab/tree/3918a5ad)
Blood and Rattle still took a map lock. Blood also converted the target
to a key. C# already skipped the dictionary. At
[ec7d5dc2](https://github.com/davidfowl/wirelab/tree/ec7d5dc2)
the same driver checked 64 replies per connection through the public
library in each language. The protocol fixtures never served this load.

### What repeated across both passes?

**Only Blood with four clients improved throughput, CPU per GET and p99
in both passes.** Its median moved from 17,816 to 32,794 GETs/s in the
first pass and from 20,649 to 37,577 in the second. We changed more than
one thing. The data cannot isolate the cost of locking.

| Clients | Store | GETs/s before → after | CPU µs/GET | Peak MiB | p99 µs |
|---:|---|---:|---:|---:|---:|
| 1 | C# | 4,672.5 → 6,065 | 245.17 → 183.05 | 41.35 → 40.52 | 1,881 → 994 |
| 1 | Blood | 17,978.5 → 20,317.5 | 25.47 → 22.05 | 2.53 → 2.52 | 337 → 271 |
| 1 | Rattle | 20,724.5 → 20,388.5 | 19.27 → 19.15 | 1.15 → 1.13 | 195 → 170 |
| 4 | C# | 12,900 → 16,680.5 | 109.98 → 86.58 | 40.48 → 39.65 | 2,805 → 1,801 |
| 4 | Blood | 19,717.5 → 36,222 | 36.89 → 21.94 | 2.53 → 2.52 | 1,803 → 684 |
| 4 | Rattle | 26,465.5 → 32,070.5 | 37.61 → 30.36 | 1.40 → 1.38 | 1,138 → 822 |

Each side is the median of 14 trials from the saved CSVs. Each process
handled 2,048 warmup and 8,192 measured GETs. All 1,376,256 measured
responses passed. Reviewer `progress_review` independently checked the
eight manifests and recomputed the results from the 168 trials.

We ran [before](RESULTS.md#2026-12-27-before-split-1),
[after](RESULTS.md#2026-12-27-after-split-4),
[after](RESULTS.md#2026-12-27-repeat-after-1),
[before](RESULTS.md#2026-12-27-repeat-before-4), alternating which
client count ran first. The binaries matched within each revision.
The first four-client baseline saw throttling in 51 of 244 CPU quota
periods. Each later four-client capture in this series saw two.
Even the unchanged baseline Rattle binary went from 18,027 to 33,421
GETs/s. Its four-client throughput rose in one pass and fell in the
other. Keep the simpler handlers because the operation needs no shared
state. A precise speedup needs a quieter host.

### How much does warmup affect the result?

C# was sensitive to the warmup. With the same four-client workload,
its median CPU fell from 92.3 to 49.9 µs/GET and peak memory rose
from 41.35 to 59.93 MiB. A short run can miss both effects.

We repeated the **same refactored binaries** with 32,768 measured GETs
per trial. Each server started first, second and third once. We ran
the long warmup at [four](RESULTS.md#2026-12-27-warm-split-4) then
[one](RESULTS.md#2026-12-27-warm-split-1) client, followed by the short
warmup at [one](RESULTS.md#2026-12-27-short-split-1) then
[four](RESULTS.md#2026-12-27-short-split-4). All 1,179,648 measured
responses passed. Each cell compares medians from three trials with
2,048 → 200,192 warmup requests.

| Clients | Store | GETs/s | CPU µs/GET | Peak MiB | p99 µs |
|---:|---|---:|---:|---:|---:|
| 1 | C# | 8,153 → 9,036 | 168.8 → 109.2 | 59.06 → 59.15 | 720 → 576 |
| 1 | Blood | 20,815 → 20,041 | 21.2 → 22.2 | 2.53 → 2.52 | 206 → 189 |
| 1 | Rattle | 20,388 → 21,437 | 19.3 → 18.5 | 1.15 → 1.15 | 177 → 163 |
| 4 | C# | 16,699 → 25,549 | 92.3 → 49.9 | 41.35 → 59.93 | 2,004 → 1,213 |
| 4 | Blood | 32,595 → 33,768 | 27.3 → 25.2 | 2.52 → 2.53 | 936 → 839 |
| 4 | Rattle | 28,215 → 33,393 | 37.4 → 29.4 | 1.41 → 1.46 | 1,125 → 844 |

The four-client long-warmup medians for Blood and Rattle differ by
375 GETs/s. Rattle alone ranged from 30,525 to 63,331. These trials
cannot settle the ranking or establish a steady state. We did not
measure compilation events. A useful next check would alternate
warmup lengths on an isolated host and track CPU throughout each run.

To repeat this check with [fresh capture IDs](#add-a-run), use
`--trials 3 --rounds 512` and vary `--warmup 32` and `--warmup 3128`.
The `--rounds` and `--warmup` options count connections of 64 requests each.

## Did Blood lead at 78b71f3?

**Yes for four-client median throughput.** nginx led with one client.
The [one-client](RESULTS.md#2026-12-26-refresh-1) and [four-client](RESULTS.md#2026-12-26-refresh-4) runs
used the same ten artifact hashes. Each server handled 8,192 measured GETs
in each of seven rotating rounds at each load. All 802,816 responses passed
the driver checks. Reviewer `batch_review` independently recomputed the
medians and lead counts from all 98 trials and checked both manifests.

| Clients | nginx GETs/s | Blood GETs/s | Rattle GETs/s | Faster of Blood and Rattle by round |
|---|---:|---:|---:|---|
| 1 | **15,638** | 12,452 | 12,474 | Rattle 4, Blood 3 |
| 4 | 12,804 | **23,673** | 18,518 | Blood 6, Rattle 1 |

Blood's four-client median was 27.8% above Rattle's. It led the seven-server
field in three rounds. Go led twice, nginx and Rattle once each. Rattle
had a lower median p99 (1.35 vs 1.77 ms) and lower median peak resident
memory (1.29 vs 2.23 MiB). The throughput ranges overlap. At one client
the Blood and Rattle medians differed by only 22 GETs/s. nginx led five
rounds and had the lowest median p99 and CPU per GET.

The shared cgroup recorded no throttling at one client and two throttled
periods out of 682 at four. We rebuilt Blood, C# and Kestrel. The native
Rattle store matched its verdict and the same 60 source inputs as before.
Even that unchanged Rattle binary moved from 23,030 to 18,518 GETs/s at
four clients across captures. A change in historical rank or rate alone
cannot establish a regression or attribute a gain to a code change.

## Did Blood lead at d5bd199?

[One client](RESULTS.md#2026-12-26-store-1) put nginx first at 16,228 GETs/s. Blood and native Rattle were 23 GETs/s apart at their medians. [Four clients](RESULTS.md#2026-12-26-store-4) put Blood first at 23,774 and Rattle second at 23,030. Blood beat Rattle in four of seven corresponding rounds and nginx in five. Across all seven servers, Blood and Rattle each led three rounds and nginx led one. Each server runs separately within a round. Rattle had a lower median p99 than Blood in both runs. The four-client ranges overlapped substantially. With this variation we cannot establish a stable speed ranking.

These two captures used the same ten artifact hashes. We rebuilt C#, Kestrel and Blood. The cached native Rattle store from [#131](https://github.com/davidfowl/wirelab/issues/131) matched its verdict. We checked 60 source inputs against that build and reused its dependencies. Go, Node and nginx matched the [earlier artifact list](../servers/artifacts.txt). The host was shared with other work. Reviewer `err_exchange` recomputed the medians from both CSVs and compared the manifests.

A separate run of the [boundary comparison](../../comparison/boundary) completed for all four references, then stopped at the C# chunk extension PUT. It expected 201 and received the [current profile's 400](../../spec/EXTENSIONS.md). See [#184](https://github.com/davidfowl/wirelab/issues/184). The GET measurements do not establish PUT compatibility.

## What the client did

The [Linux driver](../library.py) opens a loopback connection, sends 64 serial GETs to `/control/links` and checks every response. It checks the status, Date, label, ordered links, length, three payload bytes and final close. Each lane waits for a complete reply before issuing the next request. It includes setup on the first request and EOF on the last. This closed-loop traffic stops adding work during a stall. Use [paced streams](../occupancy) to study scheduling lag.

One trial starts a fresh process for each server. The first server rotates after each trial. The defaults spread 2,048 warmup and 8,192 measured requests across either one or four clients. We preserve every trial, including outliers.

| Column | How to read it |
|---|---|
| Req/s and range | Median and extremes of completions divided by client wall time, including validation and coordination |
| CPU µs/GET | Server process CPU across threads divided by completed requests. The driver also competes for the host's CPU quota. |
| Peak MiB | Median of process high-water marks and resident samples, including startup, warmup and shared pages. Kernel queues are outside this measure. |
| p50 and p99 | Medians of the individual trial percentiles. Raw per-request latency samples are unavailable. |

The [applications differ](../servers#how-to-read-the-numbers). nginx returns a configured body. Kestrel uses Minimal APIs. These numbers describe those applications on this host. Use the [paired .NET tests](../paired) to isolate a runtime or writer change. Keep [BenchmarkDotNet](../dotnet), [Blood microbenchmarks](../blood/scans) and [Rattle batch timings](../rattle/fields/hyperfine) in their own units.

## How to read the lead counts

For each round the report compares the elapsed nanoseconds to complete the same number of validated GETs. Comparing the raw time avoids ties caused by rounding requests per second. The “p99 leads” column counts rounds with the lowest recorded 99th percentile. Exact ties give each leader credit. A round compares only the servers in that run. A trial in the three-server warmup experiment has a different field from a seven-server trial.

For example, at four clients Blood had the lowest p99 in three rounds, yet Rattle had the lower median p99 across the run. A count tells you how often a server led. The latency values tell you how large the differences were.

## What survives in Git

* The [legacy index](legacy.json) points to the five existing CSVs and records their digests. For the first three, the commit is where the results were recorded. The exact binary hashes are unknown. The last two have a [source and binary list](../servers/artifacts.txt).
* Each new capture creates a unique directory with `manifest.json` and `trials.csv`. The manifest records UTC start and finish, checkout commit, binary hashes, workload, command, runtime, CPU affinity, quota and operator notes. A matching Rattle verdict is required. This is an artifact identity check. Build inputs and any reuse still need documenting.
* A failed run keeps the partial CSV, reason and nonempty stderr. An interrupted process can leave a running manifest. Neither contributes to the medians. Preserve those attempts and choose a new name for the retry.
* The [reader](samples.py) recomputes rates, process CPU and memory from the counters. It checks the complete rotating roster and workload in addition to checking latency ordering. The lower bound on the time represented by the two percentile ranks must fit inside the combined lane time. This cannot reconstruct the latency distribution.

## Comparing loads

Use `--pair` to check a one-client and a four-client capture together.
Both must be complete and match on source revision, artifact hashes,
server order, trial count, warmup and measured requests. Host settings
must also agree, apart from the observed CPU counters. Matching inputs
cannot guarantee equal load on the machine.

New captures include the first CPU model reported by Linux, when available.
The driver samples `cpu.stat` before and after a run. It looks up the
process's cgroup v2 path under `/sys/fs/cgroup` and reads `cpu.max` there.
A missing counter set means unknown. Older captures lack these snapshots.

The delta covers the whole group, including server startup, warmup,
validation, client scheduling and other work. Throttled time can add up
across multiple CPUs. It cannot tell us how long an individual request
waited or which server was throttled. Even zero local throttling leaves
other sources of contention, including limits higher up the hierarchy.

## Add a run

Use a clean checkout on Linux with Python 3.11 or later. Build the [application stores](../../comparison/boundary#reproduce-the-run) and confirm the intended binaries. Leave the ports free. Use `python -m bench.history.capture` for persisted comparisons. Run from the repository root with a new lowercase ID for each attempt.

```sh
source env.sh
id=$(date -u +%Y%m%d-%H%M%S)
for lanes in 1 4
do
    python -m bench.history.capture "$id-store-$lanes" --lanes "$lanes" \
        --go-origin "$out/origin" --nginx "$out/nginx/objs/nginx" \
        --note "$build_and_host_notes"
done
```

Set `build_and_host_notes` to describe the builds, host sharing and limitations. Omit both executable options for just C#, Blood and native Rattle. The capture uses the existing driver and checks source and binary identities again after it exits. The checks cannot detect an intervening change that was later reversed. Use an isolated checkout to avoid races.

Refresh the two derived files after the capture, including after failures. The standard `verify.sh` run checks the stored trial digests and fails on stale output. These offline checks do not start servers or time new requests. The optional base check rejects changes to previously recorded observations. Pass the commit before your change or a fetched base branch.

```sh
python -m bench.history.report --write
python -m bench.history.report --base origin/main --pair "$id-store-1" "$id-store-4"
python -m unittest bench.history.test_samples bench.history.test_capture bench.history.test_report bench.test_library
```

Inspect the new manifests, logs and trial files before committing them with `RESULTS.md` and `summary.csv`. Local-only runs remain local until committed and pushed. No external service or expiring CI artifact is required.
