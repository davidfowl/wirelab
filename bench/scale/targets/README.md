# Which CPU targets have evidence?

## Decision before replay

Apply the [scale comparison guidance](../README.md) to the archived
rows in [#295](https://github.com/davidfowl/wirelab/issues/295) and
[#297](https://github.com/davidfowl/wirelab/issues/297). Pair CPU per
checked GET by case, trial and warmup. Report both medians, how often
the server used less CPU, and the median of within-round ratios. Use
nginx with four workers as the issue reference. Keep one-process nginx
separate. Classify a paired difference under 10% as a tie, using exact
fractions of the printed values. Show ties even if all rounds point in
the same direction. This implements a descriptive convention. It cannot
establish statistical significance, change a release threshold or judge
a newer build.

## The reference changes the conclusion

**64 KiB is the common gap.** In the [longer warmup](../csharp-watch.csv)
all three servers tied four-worker nginx there. All three used more
CPU than single-process nginx. On the small response and the two
many-connection cases, warmed C# used less than four-worker nginx.
Every one of those comparisons reversed with the short warmup.

Each cell below is the median percentage difference from four-worker
nginx within a round. Negative means less CPU per checked GET. The
first row group used the standard warmup and five rounds. The second
used 200,000 warmup requests and seven rounds. Both use the C# build
after the socket watcher change. Four clients send at once, even with
1,000 connections open.

| Warmup | Server | 3 bytes | 64 KiB | 100 open | 1,000 open |
|---|---|---:|---:|---:|---:|
| short | Blood | -29.51% | -2.41% | -44.59% | -39.05% |
| short | Rattle | -5.92% | +8.41% | -35.48% | -34.74% |
| short | C# | +212.49% | +171.24% | +157.08% | +159.16% |
| warm | Blood | -30.71% | +4.69% | -45.62% | -44.39% |
| warm | Rattle | -1.35% | +4.96% | -34.24% | -40.85% |
| warm | C# | -21.24% | -3.33% | -36.26% | -32.58% |

At 64 KiB in the second group, Blood was lower than four-worker
nginx in 3/7 rounds, Rattle in 2/7 and C# in 4/7. Compared with
one nginx process the paired changes were +22.48%, +25.21% and
+21.90% respectively. Keep both references. An earlier
[ten-round run](../watch.csv) put Blood below four-worker nginx in
9/10 rounds at 64 KiB. Even there the paired difference of −6.28%
was inside the tie range. At 3 bytes and 100 open the corresponding
differences were −24.82% and −49.13%, both lower in all ten rounds.

The early archive is from [b70da6ad](https://github.com/davidfowl/wirelab/commit/b70da6ad).
The later one is from [301951ad](https://github.com/davidfowl/wirelab/commit/301951ad).
They span different versions and conditions. Do not combine their
rounds. Replay reports 1 MiB separately as well, using the recorded
20,000-request long warmup for that size. See [scale](../README.md)
for throughput, memory, pinned reference setup and caveats. The CPU
metric belongs to the server process. It cannot explain how much of
a client latency was spent waiting for the client to run. This is
historical evidence, with no fresh server execution or readiness award.

## Reproduce

From the root with the pinned Lean toolchain, run the following offline.

```sh
source env.sh
python -B -m bench.scale.targets.report
python -B -m unittest bench.scale.targets.test_report
```

The [report](report.py) checks all 940 input rows, including the
earlier C# control and other servers. It requires the recorded request
sizes, counts, connection counts and complete trial identities. Pairs
use the same numbered round, never sorted marginal values. The
[tests](test_report.py) show a case where the marginal medians are
equal despite a 50% paired reduction. A common scaling error in both
CPU clocks can preserve every ratio. These records cannot authenticate
a clock or prove the binary identity. [Ratio.lean](Ratio.lean) checks
the exact band calculation for all 90 median ratios. Its proof assumes
a positive reference and accepts the grouping and median from Python.
No concurrency rule changes here.

Reviewer blood_progress ran the eight tests and report from a
separate b43d10d3 archive and reproduced both 64 KiB comparisons.
Zero or negative CPU, a duplicate and a changed request count were
rejected. Multiplying only Blood CPU by 0.7 passed structural
validation and changed the ranking. The reviewer checked both
10% endpoints and a ratio just inside each boundary.
