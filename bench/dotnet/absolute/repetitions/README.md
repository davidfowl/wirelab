# Did the long-target slowdown repeat with fixed binaries?

In [#183](../control) the private absolute URI change crossed the
long-target investigation threshold in one of three experiments. After
[building once](capture_fixed.py) and repeating the entire run twice,
we saw no further crossing. The original observation stands. We cannot
attribute the difference to the rebuilds or claim the change is faster.

The allocation result held across both repetitions. For the absolute URI
with a query, all 16 pairs saved **64 managed bytes per request** on the
measuring thread, from 887.88 to 823.88 on average within each process.
The three origin-form workloads saved zero. This is a private experiment.

## Compare the timings with a control

Each cell shows the median paired change in CPU time, the median paired
change in elapsed time and the count slower on both. Positive means the
second label took more time. The identical comparison launches the stock
binary twice. We retain the original rule to investigate when seven or
more of eight pairs are slower on both metrics and both median increases
exceed 5%.

| Capture | Input | Same2 vs same1 | Slice vs stock |
|---|---|---:|---:|
| [First](results/first/runs.jsonl) | Links | +5.8%, +5.8%, 5/8 | −5.0%, −4.8%, 4/8 |
| First | Absolute with query | +2.0%, +1.5%, 4/8 | −1.6%, −1.1%, 4/8 |
| First | Escaped | −8.5%, −10.3%, 3/8 | −4.3%, −4.3%, 4/8 |
| First | Long target | −1.7%, −1.6%, 4/8 | +0.2%, +0.2%, 4/8 |
| [Repeat](results/repeat/runs.jsonl) | Links | −12.2%, −12.3%, 3/8 | −10.0%, −9.5%, 3/8 |
| Repeat | Absolute with query | −11.6%, −12.8%, 3/8 | −5.6%, −4.6%, 3/8 |
| Repeat | Escaped | −10.2%, −10.2%, 3/8 | −9.8%, −9.9%, 3/8 |
| Repeat | Long target | −5.9%, −9.5%, 3/8 | −12.0%, −7.0%, 2/8 |

Median process peaks in same1, same2, stock and slice order were 69.90,
69.80, 69.90 and 69.93 MiB, then 69.85, 69.95, 69.87 and 69.88 MiB.
Each peak includes startup and all four workloads. The repeated control
changed by more than the candidate on the absolute URI. A lower median
alone would be weak evidence for shipping.

[First host](results/first/host.json) · [Repeat host](results/repeat/host.json) · [Driver and library hashes](results/jobs.json)

The [capture revision](https://github.com/davidfowl/wirelab/commit/f741223)
used a shared Linux host pinned to CPU 2, .NET 11.0.1, tiering disabled,
and a reported processor count of two. The [schedule](../control/capture.py)
balances both orders of the pairs and both orders within each pair.
Every process serves all four inputs in the same order. Each input has
4,096 warmups and 16,384 measured GETs over in-memory connections. Across
64 fresh processes this is 4,194,304 measured GETs. Reviewer err_exchange
independently recomputed the results and checked the hashes. The timings
include validation and exclude sockets.

## BenchmarkDotNet cross-check

The same assemblies ran four in-process jobs with the same tiering and
processor settings, three warmups, five measured iterations and a target
iteration time of 150 ms. Each cell gives managed bytes per operation and
the median raw µs per operation over all five workload iterations.
Operations are requests. These times include the benchmark harness
overhead and do not measure process CPU.

| Workload | [Stock 1](results/1-stock.json.gz) | [Slice 2](results/2-slice.json.gz) | [Slice 3](results/3-slice.json.gz) | [Stock 4](results/4-stock.json.gz) |
|---|---:|---:|---:|---:|
| Links | 672 / 1.958 | 672 / 1.776 | 672 / 1.821 | 672 / 2.143 |
| Absolute with query | 888 / 1.944 | 824 / 2.155 | 824 / 2.300 | 888 / 2.950 |
| Escaped | 2,432 / 3.998 | 2,432 / 4.585 | 2,432 / 4.320 | 2,432 / 4.135 |
| Long target | 8,832 / 5.469 | 8,832 / 5.937 | 8,832 / 5.446 | 8,832 / 5.667 |

The absolute case moved from 888 to 824 B/op in both comparisons. Stock
was faster in the first pair and slower in the second. Both slice jobs
took longer than either stock job on the escaped case. The fresh-process
medians above went the other way. Keep the methods separate.

## Reproduce #192

From the repository root with the pinned SDK, BenchmarkDotNet package
and an available Linux CPU, use a new directory for each capture.

```sh
source env.sh
d=bench/dotnet/absolute/repetitions
python "$d/check.py"
python "$d/test_check.py"
out=$(mktemp -d)
taskset -c 2 python "$d/capture_fixed.py" "$out/data"
python "$d/check.py" "$out/data"
```

Replay needs only Python. It checks the original schedule, matching
host settings, identical assembly hashes across runs, job order, report
digests and all five raw workload iterations. The negative control
changes the driver or candidate for the entire repeat. The repeat still
passes alone and fails when checked against its partner. Assembly
identity depends on the capture process recording the files correctly.
Sampling before and after a job cannot exclude a temporary replacement.
