[BenchmarkDotNet](../README.md) / Independent launches

# Does the span change slow down one-byte reads?

The [first two jobs](../README.md#did-the-two-slower-cases-repeat) each ran a single process per build for this workload. [#144](https://github.com/davidfowl/wirelab/issues/144) asked whether the result holds across launches. Both workloads issue the same GET, return two Link fields and check the same response bytes. The stream returns one byte per read for `split` and the full request for `links`. Every read completes inline. The [C# changes](https://github.com/davidfowl/wirelab/commit/df51c33) concern complete request lines and fields, target parsing and response writing. The difference between workloads includes the cost of calling the test stream more often.

## What happened across launches?

With default tiering, the span build cost more CPU and elapsed time for one-byte reads in **six of eight pairs**. With tiering disabled it lost on both measures in two of eight. Neither reached the seven-pair threshold. We still see enough variation to leave the size and cause of any penalty uncertain. Every case measured 672 managed bytes per request.

The whole-request control matters. With default tiering, `links` also slowed down at the median. Subtracting it from `split` within each process gave a higher elapsed difference in only four of eight pairs. A repeatable cost specific to one-byte reads would be hard to establish from these results.

Each build column gives the median and full range across eight process means in µs per request. Paired change is the median percentage change within each pair. “Slower” counts pairs where the span build cost more on that metric.

| Tiering | Case | Metric | Scalar | Span | Paired change | Slower |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| default | links | CPU | 2.035 (1.577–2.391) | 2.162 (1.729–4.120) | +21.2% | 5/8 |
| default | links | wall | 1.858 (1.409–2.120) | 1.932 (1.711–3.079) | +18.3% | 5/8 |
| default | split | CPU | 3.866 (3.357–5.290) | 4.323 (3.408–10.681) | +14.6% | 6/8 |
| default | split | wall | 3.734 (3.221–5.586) | 4.156 (3.261–10.779) | +10.6% | 6/8 |
| default | difference | CPU | 1.704 (1.373–3.357) | 2.340 (0.102–8.850) | +36.6% | 5/8 |
| default | difference | wall | 1.795 (1.408–3.825) | 2.172 (1.008–9.035) | +6.7% | 4/8 |
| disabled | links | CPU | 2.950 (2.441–3.815) | 2.848 (2.187–3.357) | -4.2% | 3/8 |
| disabled | links | wall | 2.821 (2.346–3.638) | 2.717 (2.029–3.217) | -3.8% | 4/8 |
| disabled | split | CPU | 5.061 (4.425–6.205) | 4.857 (4.120–8.291) | -3.1% | 2/8 |
| disabled | split | wall | 4.999 (4.288–6.085) | 4.729 (4.024–8.116) | -1.2% | 3/8 |
| disabled | difference | CPU | 2.289 (1.017–3.204) | 2.136 (1.475–5.239) | +0.2% | 4/8 |
| disabled | difference | wall | 2.306 (1.171–3.205) | 2.263 (1.629–5.167) | +10.3% | 4/8 |

The span build in default pair 2 had a 10.779 µs split mean. A build ran on another CPU and the shared cgroup reported one throttled period during that interval. We kept it. Across all 64 measurements, the observer window lasted 1.016–1.565 times the sum of the timed work. This limits the precision of the process CPU estimate.

## Quiet control

We [scheduled a separate repeat](https://github.com/davidfowl/wirelab/issues/144#issuecomment-8075796134) with competing project builds paused and no observed quota throttling. For each tiering mode the scalar build ran first, then the span build twice, then scalar again. The two builds each lost one default-tiering split pair on both metrics. Median elapsed time was 3.971 → 3.838 µs and CPU was 4.145 → 4.018 µs. With tiering disabled the span build took longer in both elapsed comparisons (median 4.549 → 4.988 µs), with higher CPU in one pair and equal CPU ticks in the other.

This small repeat reversed both elapsed median directions from the larger run. It gives little reason to change the implementation on its own. The [raw control data](control.csv) remain separate from the original eight pairs.

## Method

The [launcher](run.py) runs the same [BenchmarkDotNet method](../Program.cs) from ec0632c against the scalar library from a103b53 and the span library from 9a782ac. It launches 32 fresh processes. Within a pair the two builds run consecutively. The next pair reverses their order. After every two pairs the two tiering modes swap places. Each combination of build and tiering runs first four times and second four times within its pairs.

Each child uses BenchmarkDotNet's in-process toolchain so its process CPU clock covers the benchmark. The driver runs `links` then `split` in that order in every process. That shares JIT history within a build, and makes the difference sensitive to workload order. A comparison between builds uses the same order. BenchmarkDotNet warms up four times and measures six times per case. Each iteration serves 512 connections with 64 requests each. The main run covers 12,582,912 timed requests. A separate control uses the first two pairs of the same schedule, adding 3,145,728 timed requests. We kept all measured iterations. Fixing the count gives each build the same amount of work. A short iteration can have a large timing error.

* **Elapsed** is the sum of six BenchmarkDotNet WorkloadActual durations divided by 196,608 requests. MemoryDiagnoser reports managed bytes per operation.
* **CPU** is an estimate. Linux process user and system ticks are sampled from `/proc/<pid>/stat` as the observer receives the last warmup line and the sixth measurement line. This includes inter-iteration work, background compilation and GC. Observer scheduling can shift either boundary. At 100 ticks/s a tick is about 0.051 µs per request across the six iterations. The raw observer interval is included for comparison.
* **Difference** subtracts the two workload means within a process. It cannot isolate a particular server method. A nonpositive scalar difference makes the relative change undefined.

The [rule recorded before timing](https://github.com/davidfowl/wirelab/issues/144#issuecomment-8075743411) flags a mode if at least seven of eight pairs lose on both split metrics and both median paired increases exceed 5%. It can miss small changes. Passing this screen does not establish equivalent performance.

## Reproduce on Linux with cgroup v2

Run from the repository root with the .NET 11 SDK. Pick an available logical CPU. The benchmark driver and dependencies are identical on both sides. Only the server assembly changes. Keep the working directory outside the checkout.

```sh
set -eu
source env.sh
repo=$PWD
work=$(mktemp -d)
git archive a103b53 global.json src/csharp | tar -x -C "$work"
dotnet build "$work/src/csharp/Http11" -c Release -p:AllowUnsafeBlocks=false
mkdir "$work/current"
git archive ec0632c global.json src/csharp bench/csharp/Exchange.cs bench/dotnet | tar -x -C "$work/current"
dotnet build "$work/current/bench/dotnet" -c Release -p:AllowUnsafeBlocks=false
cp -r "$work/current/bench/dotnet/bin/Release/net11.0" "$work/span"
cp -r "$work/span" "$work/scalar"
cp "$work"/src/csharp/Http11/bin/Release/net11.0/Http11.dll "$work/scalar/"
(
  cd "$work"
  taskset -c 2 python "$repo/bench/dotnet/split/run.py" measured
  taskset -c 2 python "$repo/bench/dotnet/split/run.py" --control quiet
)
python -m bench.dotnet.split.report "$work/measured/runs.csv"
python -m bench.dotnet.split.report --control "$work/quiet/runs.csv"
python -m unittest bench.dotnet.split.test_report
```

The launcher requires a new output directory. It keeps the BenchmarkDotNet logs and JSON exports there. The committed [main run](runs.csv) and [separate control](control.csv) retain the raw CPU and elapsed counters, observer intervals, CPU quota throttle counts and bytes per operation. Use `python -m bench.dotnet.split.report` to summarize the main run and add `--control` to review the second run.

2026-12-25. Linux 6.18.64, AMD EPYC 9V74, CPU 2 with a four-CPU cgroup quota. SDK 11.0.101, runtime 11.0.1 and BenchmarkDotNet 0.16.0-preview.2. Both modes set DOTNET_PROCESSOR_COUNT=2 as in the original measurement. The disabled mode sets DOTNET_TieredCompilation=0. The benchmark process ran at ordinary priority.

| Assembly | SHA-256 for this run |
| --- | --- |
| Benchmark driver | `19b3caa5d49e7beccbe043e2f4b0256fa4172e97566ed4280caff43f67023d4a` |
| Scalar | `c4b900598e53bbf0733d6ee376f458ab54ec06131d0d7dccf77cb9d43198d6b4` |
| Span | `ee3f985dacf2c928d7ceea0d32f2cb6d621a536a960140b9ea39d3e9027da71e` |
