[Error writes](../README.md) / [#170](https://github.com/davidfowl/wirelab/issues/170)

# Does the handler slowdown repeat?

**The allocation saving repeated. The earlier CPU result changed direction.** A handler throws before committing a response. At the time of this measurement the public server serialized an empty 500 via strings. The [private build](https://github.com/davidfowl/wirelab/blob/c361d0f/bench/dotnet-error-writes/ErrorWriter.cs.in) wrote UTF-8 directly into the connection buffer. After [#176](https://github.com/davidfowl/wirelab/issues/176), the same driver uses the shipping byte writer and reconstructs the old calls for the stock comparison. Both [check the response](../Exchange.cs) on every operation.

The [earlier run](../README.md#measurements) found the private handler slower on both CPU and elapsed time in six of eight tiered pairs. Median paired changes were +38.3% and +45.0%. Here the corresponding count was three. The old and new samples use different drivers. Keep both results.

## Same application, three launches

Each block runs the stock library, the private writer and **the identical stock binary again**. All arms start a fresh process. Each precedes either other arm four times per tier setting. A separate mode disables tiered compilation. The [schedule](capture.py) alternates which mode runs first.

1. Warm up 4,096 successful exchanges. Measure 16,384, then serialize that first result as in the original driver.
2. Warm up 4,096 throwing exchanges. Measure 16,384 for the early result.
3. Measure another three consecutive windows of 16,384 each before printing the handler results. Sum the three windows within each process. These form one later observation per arm in each block.

For each pair divide the second measurement by the first, then take the median change across eight blocks. Each cell shows **CPU change / elapsed change / pairs slower on both**. Positive values mean more time. The original investigation threshold requires at least seven of eight pairs slower on both measures and both median increases above 5%. No comparison met it.

| Tiering | Window | Private vs stock | Stock repeat vs stock | Private vs stock repeat |
|---|---|---:|---:|---:|
| On | Success | +5.5% / +11.6% / 5 | −10.8% / −10.8% / 1 | +5.2% / +12.2% / 4 |
| On | Early | −14.0% / −14.0% / 3 | −5.1% / −5.2% / 4 | −16.8% / −16.4% / 2 |
| On | Later | −12.8% / −12.6% / 3 | +0.4% / +2.0% / 4 | −2.0% / +2.2% / 4 |
| Off | Success | −1.0% / −1.0% / 4 | +14.6% / +14.4% / 6 | −15.1% / −15.2% / 3 |
| Off | Early | −8.0% / −8.2% / 3 | −2.9% / +4.4% / 3 | −13.3% / −13.3% / 3 |
| Off | Later | −15.3% / −15.3% / 2 | −3.8% / +3.7% / 3 | −16.2% / −17.6% / 2 |

Changing only the stock reference reverses the sign of the later tiered elapsed result. Even the same binary on success with tiering off went up 14.6% in CPU. This experiment cannot establish a speedup or exclude a regression.

## When did the runtime compile methods?

The [driver](Program.cs) samples global and current-thread JitInfo counters just outside the timed region. In four of the 24 tiered processes the global method count increased in the early handler window. It increased in **all 24** over the later windows. The current-thread count never increased in those handler windows. No handler window with tiering disabled reported an increase. We cannot attribute the changes to a particular method or infer that a zero count means compilation has finished.

In block 1 the stock process compiled 164 methods during the third handler window. Its global compilation counter advanced by 622.7 ms over a window with 903.8 ms elapsed and 656.6 ms of process CPU. These counters have different scopes. Compilation time can overlap other work. We never subtract it.

## Allocations and timing

The separate [BenchmarkDotNet comparison](results/bdn.json) used the same two assemblies with runtime defaults, three warmups and five actual workload iterations per launch. These medians include all five iterations without overhead adjustment or outlier removal.

| Launch | B per exchange | Median µs per exchange |
|---|---:|---:|
| Stock | 1,712 | 4.242 |
| Private | 1,208 | 4.614 |
| Private | 1,208 | 4.856 |
| Stock | 1,712 | 5.044 |

Both pairs saved **504 managed bytes**. The synchronous driver thread in the process comparison also measured 1,712 → 1,208 bytes with tiering off. With tiering on the stock median was 1,736 bytes. Successful exchanges stayed at 912. Median peak working set for stock, private and stock repeat was 58.98, 58.89 and 58.96 MiB with tiering on and 69.70, 69.49 and 69.78 MiB with it off. This peak includes startup. The process CPU measurement includes every thread. Neither metric isolates a buffer.

## Replay

The [raw process rows](results/windows.jsonl), [build hashes](results/builds.json) and [host settings](results/host.json) are from [c361d0f](https://github.com/davidfowl/wirelab/commit/c361d0f) on a shared Linux AMD EPYC 9V74 host, SDK 11.0.101 and runtime 11.0.1. The capture reused the original project with only the driver and exchange in each temporary benchmark source directory. The parent project now explicitly selects those files, so a direct build also excludes the other entry points.

From the repository root, run the following commands to check saved evidence, then make a new capture on an available CPU.

```sh
source env.sh
cd bench/dotnet-error-writes/handler
python compare.py
python -m unittest test_compare
out=$(mktemp -d)
DOTNET_PROCESSOR_COUNT=2 taskset -c 2 python capture.py "$out/results"
python compare.py "$out/results"
```

At 85b7cd0 reviewer `err_lifetime` replayed all four tests and recomputed the paired results with exact rational arithmetic from a fresh archive. That checks the published numbers. A fresh machine can give different timings. The workload includes exception handling and byte validation on one in-memory exchange per connection. Socket throughput, persistent connections, tail latency and the original [small-response comparison](https://github.com/davidfowl/wirelab/issues/5) remain separate questions. See the [writer proof](../../../verification/error_writer) for the current connection to the shipped code.
