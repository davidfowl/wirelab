# Checking one byte at a time

The [prefix search](../../README.md) regressed on short paths and early
escapes. This [second candidate](../../membership.patch) uses safe
`ByteSet.contains` to replace the comparisons on each ordinary path or
query byte. A percent sign still takes the original two-hex-digit branch.
The authority grammar stays scalar. There is no size cutoff.

Use the [same build and paired methodology](../../README.md#reproduce-the-original-probe-and-socket-runs)
and select the membership patch. The standalone probe now also samples the
child process's total user plus system CPU from Python's `resource.getrusage`
before and after each invocation. That measurement includes startup and
exit. The inner wall clock spans only the repeated calls. Neither measures
just a single request in isolation.

```sh
source env.sh
out=$(mktemp -d)
python -m bench.blood.scans.build "$out" --variant membership
python -m bench.blood.scans.check "$out"
python -m bench.blood.scans.run "$out" --client-cpu 0 --server-cpu 3 > "$out/paired.csv"
taskset -c 3 python -m bench.blood.scans.probe "$out" > "$out/probe.csv"
python -m bench.blood.scans.report "$out/paired.csv" "$out/probe.csv"
```

The [exploratory probe](busy-probe.csv) ran on CPU 1 during compilation
elsewhere, with elapsed time only. The [second probe](replay-probe.csv)
ran on CPU 0 while a separate build occupied CPU 3. It recorded lower
process CPU in 12/12 short, 10/12 long, 12/12 early, 11/12 late and
10/12 dense pairs. The host run and matching probe below use CPU 3 with
the same native probe binary.

Both examples passed `blood check`, the bounded scalar comparison and
32 split-write query cases with a pipelined successor per host. The clean
build reproduced the exploratory probe byte for byte. Relative to the
prefix experiment, the baseline hash is unchanged and the candidate
executable shrank from 530,824 to 529,800 bytes. File size does not
establish a runtime allocation difference.

```text
37067fab318f24c715986baf2b7091935992f52b410d26e448de876057c67153  baseline
4e748dbd59fc8139c42b47433e00d3041a342c51b331fb1b4c5462afca959e69  candidate
73f4ba2089b7b2429eca8470b41fc44a7a749a8bd7f8c45210d061a596fa218a  probe
```

## Decision

**Keep this variant experimental.** In the [standalone run](probe.csv),
the candidate won 59 of 60 process CPU pairs across five inputs. The
[public host run](paired.csv) won only 32 of 72 CPU pairs. A CPU win
counts a pair with lower candidate CPU per operation. The two experiments
answer different questions and the server is what we ship.

Medians below are baseline → membership. Scanner CPU includes its process
overhead apportioned across the iterations. Host CPU and elapsed values are
per verified GET. The p99 column is the median of host-run p99s.

| Case | Scanner CPU (ns) | Host CPU (µs) | Lower host CPU | Wall (µs) | p99 (µs) |
|---|---:|---:|---:|---:|---:|
| Short | 15.7 → 8.5 | 25.32 → 27.15 | 5/12 | 69.98 → 84.62 | 496 → 556 |
| Long | 9,708 → 5,481 | 66.49 → 55.88 | 6/12 | 160.75 → 120.89 | 1,998 → 842 |
| Split | Same input as long | 70.58 → 58.60 | 6/12 | 159.86 → 130.91 | 1,442 → 998 |
| Early | 10,001 → 5,540 | 65.66 → 76.86 | 5/12 | 157.40 → 209.67 | 1,525 → 1,864 |
| Late | 9,541 → 5,533 | 73.22 → 80.19 | 7/12 | 161.40 → 160.36 | 1,606 → 1,095 |
| Dense | 3,644 → 2,576 | 49.53 → 94.38 | 3/12 | 115.88 → 217.25 | 663 → 2,147 |

Median RSS by case stayed between 2,428 and 2,496 KiB. Some other builds
shared the CPU quota. A seven-nanosecond saving on a short path would be
small beside a 25-microsecond exchange even if the compiler generated the
same scan in the host. No causal slowdown or reliable server gain can be
inferred from these noisy timings. Retain the losses in any follow-up.

## Repeat with the other builds paused

The [repeat](window.csv) used the same binaries, CPU affinities, case
order, warmup and sample count on 2026-12-25 from 19:36:18.901 to
19:36:36.541 UTC. Reading `/sys/fs/cgroup/cpu.stat` before and after the
command showed 1,979,511 → 1,979,687 periods with `nr_throttled` unchanged
at 482,766. The four-CPU quota in `cpu.max` was `400000 100000`.
Zero throttled periods does not imply a dedicated physical machine.

| Case | Host CPU (µs) | Lower CPU | Wall (µs) | p99 (µs) | Paired p99 change |
|---|---:|---:|---:|---:|---:|
| Short | 20.10 → 18.08 | 7/12 | 49.02 → 43.66 | 246 → 136 | −4.8% |
| Long | 47.71 → 38.92 | 10/12 | 79.50 → 68.34 | 332 → 196 | −2.0% |
| Split | 47.26 → 43.23 | 8/12 | 77.11 → 71.38 | 262 → 258 | +17.9% |
| Early | 45.18 → 41.41 | 10/12 | 74.45 → 72.67 | 220 → 265 | −3.3% |
| Late | 45.88 → 39.23 | 9/12 | 78.40 → 66.71 | 237 → 165 | −21.1% |
| Dense | 40.44 → 34.95 | 10/12 | 74.29 → 63.28 | 393 → 197 | −16.3% |

These are 12 independent host starts per build. Six cases in one process
share conditions. Sum each host's six CPU samples and divide by its
6,144 measured requests before comparing hosts. This gives 41.14 → 37.48 µs
CPU per GET, with lower CPU in 11/12 pairs and a median paired change of
−12.6%. Wall time measured 78.01 → 67.53 µs and improved in 10/12 pairs.
RSS medians ranged from 2,428 to 2,498 KiB. The first host run's aggregate
CPU was lower in only 6/12 pairs. Treat this as a candidate for independent
replay. Split-write p99 got worse in 7/12 pairs and early-escape p99 went
up when comparing the separate medians.

## The independent repeat reversed the host result

Reviewer `live127_tlc` checked
[069d46f](https://github.com/davidfowl/wirelab/commit/069d46f38a8fb58e40c73ed0ee811392db9ec1a4)
in a separate checkout. They matched all three binary hashes and replayed
32 split-write checks per host and both timing commands with the supplied builds.
This checks the observations. Building independently is still open.

The [independent probe](independent-probe.csv) replicated lower scanner CPU
in 58/60 pairs. In the [host replay](independent.csv), however, the
candidate used less CPU in only 5/12 whole-host comparisons. Candidate CPU
medians in isolation looked better (50.08 → 43.57 µs), while the median
change **within each pair** was **+7.9%**. Elapsed time increased by
22.3% within pairs. The paired short and split-write p99s were up 55.3%
and 39.6%. No additional cgroup throttling was recorded.

Launch order matters. A is baseline and B is membership. Comparing the
candidate with baseline, host CPU changed by −10.9% in AB pairs and
+30.2% in BA pairs. In the preceding quiet run those changes were −12.7%
and −12.4%. The reviewer noticed that rotating the workload after each
pair assigns each rotation to just one launch order.

## Balance the next comparison

Use the **same six cases in the same order for all four hosts** in one
ABBA group, then rotate. Six groups put every case into every position in
both launch orders. Keep the original schedule available to replay the
older CSVs. The report checks actual row order and rejects incomplete
groups and swapped case labels.

```sh
python -m unittest bench.blood.scans.test_schedule
python -m bench.blood.scans.run "$out" --client-cpu 0 --server-cpu 3 --abba > "$out/abba.csv"
python -m bench.blood.scans.report "$out/abba.csv"
```

Read the six `group` comparisons alongside the twelve `host` pairs and
the individual cases. Each group pools the CPU and request totals of the
two A hosts and compares their cost per request with that of both B hosts.
The same calculation applies to elapsed time. Equal request counts cancel
a linear drift across four launches in a synthetic test. The design cannot
cancel arbitrary scheduling delays. The report keeps each case's p99
separate. A mean of percentiles would hide the individual tail behavior.

## Balanced result

The [ABBA host run](abba.csv) on 2026-12-25 from 19:47:39.845 to
19:48:10.797 UTC had zero throttled periods out of 310. Each group
launched four separate processes in the specified order on the same
CPUs and validated 24,576 measured requests, plus warmup.

| Comparison | CPU median change | Wall median change | p99 median change |
|---|---:|---:|---:|
| Short | −16.4% | −16.1% | −47.0% |
| Long | −30.0% | −29.6% | −49.5% |
| Split | −24.6% | −22.4% | −41.7% |
| Early | −30.2% | −32.6% | −61.7% |
| Late | −26.8% | −26.7% | −57.2% |
| Dense | +10.4% | +11.7% | +82.6% |

These are paired changes. CPU and wall were lower in 8/12 host pairs
each. Pooling the two launches of each build per group reduced CPU in
4/6 groups and wall in 3/6. Median RSS rose by 4 KiB in every case.
A faster scanner and encouraging ordinary-path timings do not establish
a server improvement without regressions. The experiment leaves the
production predicate unchanged.
