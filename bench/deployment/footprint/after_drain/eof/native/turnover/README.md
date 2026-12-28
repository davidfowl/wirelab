# When does the apparent memory saving reverse?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Native AOT comparison](../) ·
[Measurements](turnover.jsonl) · [Replay](report.py)

**The same patch can look better or worse depending on when we stop.**
In 16 matched pairs, the [EOF shortcut](../../skip.patch) allocated
65,296–398,784 fewer bytes by the final open sample. Yet the patch held
more resident memory in ten of those pairs. Keep the original
[failed release decision](../).

## One workload, four stopping points

Each process serves two groups of 1,000 connections with 16 waves of
1,000 GETs each. A third fresh group varies in length. Each group also
gets one warmup and one final reuse GET per socket. The two builds in
a pair always serve the same number of GETs. At each length, two launch
orders and two sender widths give four pairs. The second round reverses
the entire first round.

The table shows patch minus stock, from the smallest to largest
difference across the four pairs. Negative means the patch held less.
Open is just before the last reuse sweep. Empty follows all closes and
at least 250 ms without a peer. PSS counts the process share of resident
pages. It excludes kernel socket memory.

| Final waves | Gen 0 count at open, both builds | Open PSS Δ KiB | Empty PSS Δ KiB | Lower open PSS |
| ---: | ---: | ---: | ---: | ---: |
| 2 | 3 | −560 to −68 | −1,200 to −468 | 4/4 |
| 8 | 4 | +252 to +1,244 | +248 to +1,328 | 0/4 |
| 16 | 4 | +432 to +2,124 | +456 to +2,120 | 0/4 |
| 32 | 4 | −1,560 to +10,828 | −1,696 to +9,524 | 2/4 |

The largest difference occurred with four senders and 32 waves in
round one. Reversing the launch order gave −668 KiB. Both readings
stay in the result. We changed the amount of work and elapsed time.
The samples bracket a collection in these runs. They cannot isolate
the collection as the cause of the reversal.

## Did the patch keep 12 MB of extra objects alive?

With two waves, stock reached its fourth Gen 0 collection between
the final open sample and the empty sample in all four runs. The
patch stayed at three. At empty, the patch's managed heap estimate
was **10.9–12.4 MB higher** while its PSS was lower. The estimate
includes garbage still waiting to be collected.

Only after the last natural sample, each process performed two
aggressive full collections with a wait for finalizers in between.
Across all 16 pairs, the absolute difference in the managed estimate
then stayed below 76 kB. Process PSS still differed by up to 2,572 KiB.
This control gives no object inventory. It changes collector state
and does not predict what an idle deployment will release on its own.

## Reproduce

Use the Linux x64 [build instructions](../#reproduce) for the probe
and client. The archive reuses those exact binaries. From the repository
root, with CPUs 0–4 available and a fresh output directory for capture,

```bash
set -e
source env.sh
d=bench/deployment/footprint/after_drain/eof/native
m=bench.deployment.footprint.after_drain.eof.native.turnover
python -B -m "$m.report"
python -B -m unittest "$m.test_report"

umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
out=$(mktemp -d)
bash "$d/build.sh" "$out" probe
bash "$d/client.sh" "$out"
taskset -c 0-3 python -B -m "$m.capture" "$out"
python -B -m "$m.report" "$out"
```

All 1,680,000 GETs passed validation across 32 fresh diagnostic processes.
Of these, 1,488,000 were paced. The archive retains the counts and
memory samples. Use the [ordinary processes](../confirm.jsonl) for CPU
and latency comparisons.
