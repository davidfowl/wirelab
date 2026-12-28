# What survives two rounds of connection turnover?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Plan before timing](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8142655022) ·
[Ordinary processes](trials.jsonl) · [Allocation probes](probe.jsonl) ·
[Reproduce](#reproduce)

## How we separated the changes

We built four Linux x64 Native AOT applications from the same pinned
[export](../build.sh). Each ran twice per comparison, once with the
default GC policy and once with a 2 MiB Gen 0 maximum budget (suffix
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

Each group starts its own [50 ms schedule](../paced/), with one sender
per socket. Scheduled latency includes a late gate. Exchange starts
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
for mode in probe trials; do
    taskset -c 0-3 python -B -m "$m.run" "$out" "$mode"
done
python -B -m "$m.report" "$out"
taskset -c 0-3 python -B -m "$m.check" "$out"
```

This run reused the prior driver, stock and combined builds. The two
other builds used the same SDK, pin and publish flags. A fresh run
checks its own executable digests. The stored replay also checks the
shared files against the earlier observations.
