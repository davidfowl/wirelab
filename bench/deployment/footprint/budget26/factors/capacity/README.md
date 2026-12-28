# Does the sender change which HTTP requests finish on time?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Plan](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8143280711) ·
[Ordinary runs](trials.jsonl) · [Single CPU controls](placement.jsonl) · [Earlier CPU samples](../cpu/)

**The initial improvement [did not repeat](#did-the-improvement-repeat).** In the first run, allowing the driver
to run on either of two CPUs while keeping one Go execution slot reduced
first misses from 21 to 7. Adding a second Go slot gave 10 first misses.
All 2,916,000 replies passed validation, including 2,592,000 timed GETs.
No cgroup throttling was recorded. Late replies still count as misses.

| Driver | First misses | Continued misses | Late GETs | Still waiting for wave release |
| --- | ---: | ---: | ---: | ---: |
| one | 21 | 28 | 43,593 | 20,000 |
| wide | 7 | 11 | 15,870 | 7,000 |
| two | 10 | 9 | 15,331 | 3,000 |

Each row covers 864 waves. Total late GETs and first misses answer
different questions. One slow reply can hold up the next 1,000 requests.
With the wide driver, the candidate missed once in 288,000 timed GETs.
In batch 6, group 1, wave 2, all writes had returned by the deadline.
The driver had checked 999 replies. The last check finished 14.296 ms
late. We cannot locate that delay more precisely from these marks.

## What changed?

We used the exact Native AOT stores and Go driver from the
[turnover comparison](../confirm.jsonl). The machine exposes five CPUs
with a shared quota of four. We reserved CPUs 0–2 for the server,
set `DOTNET_PROCESSOR_COUNT=3` and turned off the sampler for every
launch. The earlier study used four server CPUs. Compare within this
study to isolate the sender settings.

| Driver | Allowed CPUs | GOMAXPROCS | Change from previous row |
| --- | --- | ---: | --- |
| one | 4 | 1 | Reference |
| wide | 3, 4 | 1 | The OS can place driver threads on either CPU |
| two | 3, 4 | 2 | Two Go execution slots can run application work |

This design cannot tell us what two Go slots would do on CPU 4 alone.
Linux thread affinity was checked after warmup and at the end of timed
work. GOMAXPROCS is the launch setting. The archive does not establish
instantaneous CPU occupancy.

Each of six batches runs three builds in a different order. Stock and
repeat use the same executable. The candidate, library2, combines
the first-read and writer experiments with a 2 MiB Gen 0 maximum budget.
Each build runs in all three driver modes consecutively in a batch.
Each sees all six mode orders across batches. [Capture](capture.py)
starts a fresh process for each launch. The process seeds one 1 KiB
body and serves three successive groups of 1,000 connections.

## Which changes repeated?

Match each launch to the same batch and build with a different driver.
The first three columns count pairs with fewer, equal or more first
misses across all three groups. Percentages are median paired changes
in the last group. The 18 pairs include two identical stock builds per
batch, so this summary gives stock twice the weight of the candidate.

| Change | Fewer | Equal | More | Dispatch p99 | Scheduled p99 | Server CPU/GET | Sender CPU/GET |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| one → wide | 11 | 6 | 1 | −26.27% | −44.31% | −3.98% | −8.39% |
| wide → two | 4 | 9 | 5 | −14.70% | −17.39% | +4.62% | +6.09% |
| one → two | 10 | 6 | 2 | −40.06% | −33.55% | +4.89% | −5.44% |

For one → wide, the two stock controls together had fewer first misses
in eight pairs, tied in three and had more in one. The candidate had
fewer in three and tied in three. The second slot lowered the median
scheduled p99 but showed no consistent improvement in first misses.
Dispatch runs from wave release to write start. Scheduled time starts
at the original target and includes any delay in releasing the wave.

## Did the improvement repeat?

**No.** We repeated the 54 launches on the same binaries with Go at
one execution slot throughout. This time the driver ran on CPU 3,
CPU 4 or either. We [set two criteria before timing](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8143448461).
Wider placement had to reduce total first misses and improve more
matched launches than it worsened against **each** single CPU. It
failed both criteria against both CPUs.

| Allowed CPUs | First misses | Continued misses | Late GETs | Unreleased GETs | Last group GET/s |
| --- | ---: | ---: | ---: | ---: | ---: |
| 3 | 16 | 19 | 32,854 | 16,000 | 20,879 |
| 4 | 14 | 18 | 29,032 | 12,000 | 20,869 |
| 3 and 4 | 20 | 16 | 27,622 | 10,000 | 20,885 |

All 2,916,000 additional GETs passed reply checks. Each row includes
864 waves and the median measured rate of 18 last groups. That rate
includes the final reply but no wait for a hypothetical seventeenth
wave. No throttled period was recorded. Allowing both CPUs gave fewer
late GETs despite more first misses. A stalled wave can delay the release
of several subsequent waves, so these totals need not move together.

| Change | Fewer first misses | Tied | More | Scheduled p99 | Server CPU/GET | Driver CPU/GET |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CPU 3 → either | 6 | 2 | 10 | +22.88% | +1.29% | −4.22% |
| CPU 4 → either | 2 | 10 | 6 | +9.16% | −0.02% | −1.63% |

The two identical stock controls together had 11, 10 and 14 first
misses respectively. The candidate had 5, 4 and 6. The original CPU 4
to either comparison went from 21 to 7. The repeat went from 14 to 20.
Driver placement belongs in the benchmark record. These runs give no
reliable preference for a wider CPU set.

The candidate kept its memory saving and failed the final criteria
in all three placements. Changes below use the two stock controls in
each round. The report retains the other groups and all latency checks.

| Driver CPUs | Candidate end PSS | Change | Timed CPU/GET | Scheduled p99 | Missed final criteria |
| --- | ---: | ---: | ---: | ---: | --- |
| 3 | 15.092 MiB | −33.91% | +6.05% | +26.79% | Whole and timed CPU, rate, all latencies |
| 4 | 15.053 MiB | −33.74% | −8.24% | −33.60% | Rate, release p50 |
| 3 and 4 | 15.086 MiB | −34.86% | +2.02% | −18.76% | Rate, timed CPU |

## Would we ship the candidate?

**Keep the current settings.** The candidate occupied about 15 MiB
after the third group and saved memory in every final comparison.
The table applies the [original paired criteria](../#what-passed-the-first-comparison)
to the candidate against both stock controls in the first study.
The gap is the largest absolute difference between identical controls
as a percentage of their mean.

| Driver | End PSS MiB | End PSS change | Timed CPU/GET | Release p50 | Scheduled p99 | Stock p99 gap | Final group |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| one | 15.121 | −33.24% | −17.42% | −10.11% | −40.02% | 135.06% | Pass |
| wide | 15.026 | −33.49% | −5.62% | −7.09% | −10.78% | 69.92% | Pass |
| two | 15.053 | −34.12% | −4.20% | +1.07% | −29.20% | 145.72% | Fail |

The release p50 increase fails even though it is small. Earlier groups
also missed criteria. With one, group 2 lost throughput and raised both
release and scheduled p99. With two, group 1 lost throughput and group
2 raised timed CPU, release p50 and exchange p99. The replay prints all
groups. The [earlier four-CPU failures](../#did-the-apparent-improvement-repeat)
remain open. Keep the failed repeat alongside the initial results.

## How the clock works

Every group warms each socket, runs 16 waves of 1,000 GETs scheduled
50 ms apart, checks each socket once more and drains to zero. Each
wave waits for the previous wave's last reply check. It misses if any
reply remains unchecked at the next target. The clock never resets
to a late release. First misses start a run. Continued misses inherit
delay from the preceding wave. An on-time wave ends the run.

[Lean](Streaks.lean) counts starts and adjacent late pairs using only
absolute finish times and a period. It proves that the counts partition
all missed waves on any finite grid. [Replay](report.py) independently
classifies misses from carried delay, checks individual wave timing
against [Lean](../../../first_fill/paced/Waves.lean), and judges adjacent
pairs against [Vigil](../../../../../../vigil/models/pacing.vigil).
A matching judgment includes expected violations. The checks assume
correct clocks and recorded marks. They cannot identify a slow thread
or prove future response times.

## Reproduce

Use the [parent prerequisites](../#reproduce) on Linux x64. Start at
the repository root. The archive can be checked without live sockets.

```bash
set -e
source env.sh
m=bench.deployment.footprint.budget26.factors.capacity
bash scripts/ci/vigil.sh
python -B -m unittest "$m.test_report"
python -B -m "$m.report"
python -B -m "$m.report" --placement
```

For fresh runs, reserve CPUs 0–4. The parent build supplies all the
compiler inputs for the shared manifest. Only stock and library run.
This machine used the loopback port lock because a private network
namespace was unavailable.

```bash
umask 077
ulimit -c 0
d=bench/deployment/footprint
out=$(mktemp -d)
export DOTNET_PROCESSOR_COUNT=4
bash "$d/first_fill/writer/growth/client.sh" "$out"
for arm in stock projected library combined; do
    bash "$d/budget26/build.sh" "$out" "$arm"
done
export DOTNET_PROCESSOR_COUNT=3
taskset -c 0-2 python -B -m "$m.capture" "$out" "$out/trials.jsonl"
python -B -m "$m.report" "$out/trials.jsonl" "$out"
taskset -c 0-2 python -B -m "$m.capture" --placement "$out" "$out/placement.jsonl"
python -B -m "$m.report" --placement "$out/placement.jsonl" "$out"
```
