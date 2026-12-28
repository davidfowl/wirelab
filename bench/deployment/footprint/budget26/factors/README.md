# What survives two rounds of connection turnover?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Plan before timing](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8142655022) ·
[Ordinary processes](trials.jsonl) · [Allocation probes](probe.jsonl) ·
[Handler entry and GC timing](progress/) · [Sender and server CPU](cpu/) ·
[Driver capacity](capacity/) · [Reproduce](#reproduce)

**The first group understated memory use.** With all three changes,
the C# store occupied 8.82 MiB after the first 1,000 sockets. Two
full replacements later it occupied 15.05 MiB. Closing every socket
left 15.13 MiB after a quarter second. Allocations per GET still fell
by about half. An application sizing a process needs both measurements.

**Keep the current library and GC defaults.** One setting passed
the initial comparison. In a fresh [confirmation](confirm.jsonl) its
memory improvement repeated but its latency did not.

## What stayed resident?

Medians of four ordinary launches. Open means immediately after the
last timed reply in that group. Empty means after the final reuse
sweep, all disconnects and at least 250 ms without a peer. Allocation
is a range across the three groups of **one separate probe** per setting.

| Build | Group 1 MiB | Group 2 MiB | Group 3 MiB | Empty MiB | Allocated B/GET |
| --- | ---: | ---: | ---: | ---: | ---: |
| stock | 12.921 | 16.574 | 23.148 | 23.154 | 411–416 |
| stock2 | 9.410 | 13.494 | 14.324 | 13.965 | 409–420 |
| projected | 11.088 | 17.092 | 22.797 | 24.016 | 299–307 |
| projected2 | 9.382 | 13.230 | 14.610 | 14.311 | 300–308 |
| library | 11.136 | 16.916 | 23.166 | 24.393 | 309–316 |
| library2 | 8.955 | 13.314 | 15.085 | 15.097 | 305–313 |
| combined | 9.972 | 16.018 | 18.404 | 19.531 | 192–197 |
| combined2 | 8.822 | 13.307 | 15.053 | 15.125 | 195–196 |
| stock repeat | 12.890 | 16.643 | 23.168 | 23.174 | — |

Averaging over rounds and all six orders of applying the changes,
the Gen 0 budget accounted for **6.875 MiB** of the 8.097 MiB saving
in the third group. The application accounted for 0.813 MiB and the
library 0.409 MiB. After drain the corresponding contributions were
7.754 MiB saved, 0.420 MiB saved and 0.129 MiB added. These are
means of differences, so subtracting the table medians will differ.
The budget changes the opportunity to collect. It does not specify
a resident memory limit or a time by which pages must be returned.

## What passed the first comparison?

All 1,728,000 timed GETs and 216,000 warmup and reuse GETs passed.
Compare each setting with the arithmetic mean of both stock runs in
the same round, then take the median change across rounds. Require
less open and empty PSS than **both** controls in **every** round.
CPU per GET and latency may not rise and measured GET/s may not fall.
All measures except whole-run CPU and empty PSS use the third group.
The table retains each miss, including a memory miss hidden by a
lower median.

| Build | End PSS | Empty PSS | Whole CPU | Timed CPU | Scheduled p99 | Missed criteria |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| stock2 | −38.53% | −39.80% | −8.71% | +1.67% | −26.89% | Timed CPU |
| projected | −0.85% | +4.41% | −10.38% | −13.29% | −8.54% | Both memory checks |
| projected2 | −36.92% | −37.78% | −9.34% | +8.70% | −26.80% | Timed CPU |
| library | +0.21% | +5.58% | −12.20% | −7.15% | −11.82% | Both memory checks |
| library2 | −34.49% | −34.31% | −14.51% | −12.04% | −45.82% | None |
| combined | −20.30% | −15.46% | −17.23% | +4.85% | −16.54% | Timed CPU, release p50 |
| combined2 | −34.91% | −34.72% | −8.62% | −0.48% | +27.62% | Release and scheduled p99 |

The stock controls differed by up to 90.84% of their mean for
whole-run CPU and 109.56% for scheduled p99. We kept the first stock
launch, including its 726.77 ms scheduled p99 in group one. Selecting
the one setting that passed out of seven makes a fresh run important.

## Did the apparent improvement repeat?

[Before repeating](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8142771581)
we selected `library2`, keeping the original application. We ran all
six orders of the candidate and two identical stock controls. Each
order ran with four and 1,000 senders on the same number of sockets.
These 36 fresh processes passed 1,728,000 timed GETs and 216,000
warmup and reuse GETs. None recorded cgroup throttling.

| Senders | Group 1 → 2 → 3 MiB | Empty MiB | End PSS | Empty PSS | Whole CPU | Timed CPU | GET/s |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | 8.95 → 13.33 → 15.20 | 15.28 | −34.19% | −33.80% | −4.60% | −3.59% | +0.04% |
| 1,000 | 8.97 → 13.38 → 15.24 | 15.26 | −34.17% | −33.99% | −4.44% | +4.50% | −0.07% |

| Senders | Release p50 | Release p99 | Exchange p99 | Scheduled p99 | Largest stock gap in scheduled p99 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | −9.97% | +7.49% | +17.25% | +9.12% | 104.60% |
| 1,000 | −0.84% | +46.89% | +7.00% | +22.33% | 88.48% |

The candidate used less open and empty memory than both controls in
all 12 comparisons. It missed all three p99 targets at both sender
counts. With 1,000 senders the first group passed every check, then
the second and third missed. The controls varied too much to assign
the delay to one change. Do not infer a throughput ranking from this
paced study.

### Where were the late requests?

In group three with 1,000 senders, 10,620 of 96,000 candidate GETs
missed 50 ms. In the [client observations](confirm.jsonl), 5,000
were still behind an unreleased gate, 2,704 had yet to start their
write, one write was in progress and 2,915 writes had returned with
the reply still unchecked. A delayed gate can include time spent
waiting for the last reply in the prior wave. These clocks cannot
locate the delay inside the server. With four senders every candidate
GET in the third group met 50 ms even though p99 increased relative
to stock. A fixed deadline and a relative regression check answer
different questions.

## How we separated the changes

We built four Linux x64 Native AOT applications from the same pinned
[export](../build.sh). Each ran with the
default GC policy and with a 2 MiB Gen 0 maximum budget (suffix
`2`). Only the runtime setting changes within a pair.

| Build | Store application | HTTP library |
| --- | --- | --- |
| stock | Original | Original |
| projected | Select fields and prepare a response on PUT | Original |
| library | Original | Inline the first read and start with a smaller writer |
| combined | Prepare on PUT | Change the read and writer |

The [application](../../projected_store/) retains an additional object
per key. There is one stored key and no update during timing. The
[library changes](../../first_fill/writer/) are evaluated together.
The [input check](inputs.py) requires the same managed host assembly
across library choices and the same library assembly across applications.
The compiler, runtime and observations remain trusted.

## Why three groups?

A single process serves three groups of **1,000 new connections** each.
All the original sockets in a group have to pass a final reuse GET.
The next group may begin only after the listener has zero peers again.

```text
PUT 1 KiB once
  → 1,000 warmup GETs → 16 waves × 1,000 GETs → sample open PSS
  → 1,000 reuse GETs → close all → verify drain     (repeat three times)
  → wait at least 250 ms → sample empty PSS
```

Each group starts its own [50 ms schedule](../paced/). The first
comparison uses one sender per socket. The confirmation also has
a four-sender workload with 250 sockets per sender. Scheduled latency includes a late gate. Exchange starts
immediately before the write. Release starts at the gate. Each ends at
the checked reply. GET/s includes 15 scheduled gaps in 16 waves and
cannot establish maximum throughput. CPU 4 ran the driver. CPUs 0–3
ran the server. They shared four CPUs of quota. Server CPU across
54,000 GETs includes setup of the connections, warmups, reuse, drain
and gaps for the observer. It excludes server startup, PUT and the last
quiet wait. Timed CPU counts only the 16 waves in the specified group.

The [runner](run.py) mirrors two orders and uses a fresh copy of the
stock process twice per round. Each setting has the same mean launch
position. Host load and effects of the preceding process can still vary.
The separate probes report collector configuration and allocated bytes.
No run requested a collection. PSS is the process share of resident
pages. It excludes kernel socket memory. Samples can miss earlier peaks.

## What the proof covers

Consider moving from stock to all three changes. Applying the budget
first may give a different saving than applying it last. For each round
we start at the mean of both stock readings. We follow all six possible
orders through the eight measured combinations, crediting each step
with the signed cost difference from its predecessor. We average those
six contributions per setting. This is a Shapley decomposition of this
particular difference. It distributes interactions between settings.

[Lean](Contrast.lean) proves each step changes one setting and the
three contributions add up to the observed difference for arbitrary
integer costs. [Replay](report.py) checks the signed results before
rounding. The six paths reuse measurements. They supply no independent
replications or causal guarantee. The [wave proofs](../paced/) and
[Vigil](../../../../../vigil/models/pacing.vigil) separately check the
scheduled deadlines within each group. They do not identify where
inside a server the time went.

## Checks and limits

All eight configurations passed the [store checks](check.py), including
replacement during reads, 535 EOF cases and 45 field and reuse GETs per
configuration. Lean checked 16 decompositions and 3,840 wave decisions
including the probes. Vigil judged 3,600 adjacent pairs within groups,
preserving recorded misses. The [compiled first-read checks](../paced/)
use the same two library inputs. They do not verify the native compiler
or GC. Reviewer `allocation_review` independently recomputed the
comparisons from the same observations.

## Reproduce

Use the [paced run prerequisites](../paced/#reproduce) and five
available CPUs. No nginx checkout is needed. Run from the repository
root. Use the loopback namespace launcher where available. Here the
host denied namespace creation and the runner used the shared port lock.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=4
umask 077
ulimit -c 0
d=bench/deployment/footprint
m=bench.deployment.footprint.budget26.factors
bash scripts/ci/vigil.sh
python -B -m "$m.report"
python -B -m unittest "$m.test_report"

out=$(mktemp -d)
bash "$d/first_fill/writer/growth/client.sh" "$out"
for arm in stock projected library combined; do
    bash "$d/budget26/build.sh" "$out" "$arm"
done
python -B -m "$m.inputs" "$out"
for mode in probe trials confirm; do
    taskset -c 0-3 python -B -m "$m.run" "$out" "$mode"
done
python -B -m "$m.report" "$out"
taskset -c 0-3 python -B -m "$m.check" "$out"
```

This run reused the prior driver, stock and combined builds. The two
other builds used the same SDK, pin and publish flags. A fresh run
checks its own executable digests. The stored replay also checks the
shared files against the earlier observations.
