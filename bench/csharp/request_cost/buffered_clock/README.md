# Can the C# reader avoid checking twice when input is ready?

The [earlier experiment](../pulls/README.md) found that CPU increased with the number of application reads, even when the transport supplied the same nine reads every time. We changed [one branch in the reader](https://github.com/davidfowl/wirelab/compare/777702d...9426e13). It keeps the publication check and skips the earlier clock sample only when fixed-length bytes are already available. The [decision table](../../../../spec/TEARDOWN.md#which-clock-check-can-the-c-reader-skip) explains why a chunk boundary is different.

**The change saved CPU on small streaming reads.** With default tiering the median saving for the 256 B handler was 9.08 µs per 64 KiB request. Only three of eight groups beat both repeat gaps for that single width. The stronger evidence comes from comparing the small and large reads within each process, where fixed costs cancel.

## How much CPU did we save?

The [primary comparison](https://github.com/davidfowl/wirelab/issues/33#issuecomment-8051670896) subtracts the 8 KiB cost from the 256 B cost within each process. Divide by the 248 additional data reads. Compare the average of two parent launches with two candidate launches in each group. Positive numbers mean **parent minus candidate**, in ns per extra data read.

| Tiering | Median saving | Candidate repeat gap | Parent repeat gap | Groups saving CPU | Above both gaps |
|---|---:|---:|---:|---:|---:|
| Default | 34.138 | 21.805 | 18.044 | 7/8 | 5/8 |
| Off | 72.545 | 18.581 | 17.013 | 8/8 | 7/8 |

The threshold chosen before timing required a majority above both repeat gaps in each mode, no increase in allocation and no consistent buffered slowdown. The default result clears that threshold narrowly. In group six the saving exceeded the larger gap by only 0.022 ns per read. Gaps measure observed variation, with no statistical guarantee.

| Handler | Default CPU saved, µs/request | Tiering off, µs/request | Managed bytes/request in both builds |
|---|---:|---:|---:|
| Buffered control | −0.790 | −0.318 | 66,396.5 |
| 8 KiB slice | +0.222 | +0.761 | 740 |
| 1 KiB slice | +2.053 | +3.637 | 740 |
| 256 B slice | +9.083 | +17.461 | 740 |

These are medians of paired changes over the final 12 trials. The buffered control rose in four of eight groups in each mode. The 8 KiB differences were smaller than typical variation. With 1 KiB versus 8 KiB the secondary comparison saved 32.835 and 53.798 ns per additional read.

**Warmup matters.** The selected window still recorded compilation activity in 11 of 32 default processes and zero with tiering off. Including [all 6,144 intervals](samples.csv) lowered the primary savings to 21.948 and 64.147 ns per additional read. Under default tiering the full-run buffered control used more CPU in seven groups, with a median increase of 3.751 µs/request. Only two increases exceeded both repeat gaps. At 8 KiB the full run showed seven increases too, only one above both gaps. [#34](https://github.com/davidfowl/wirelab/issues/34) tracks the startup question. The observed savings apply to the selected window and workload. We cannot assume they persist across runtimes or startup conditions.

Both pinned builds predate the shared request-body budget in [#28](https://github.com/davidfowl/wirelab/issues/28). The [separate lifetime measurement](https://github.com/davidfowl/wirelab/issues/36) after integration used two requests per connection. Do not carry the allocation numbers above over to that build.

## What changed inside a request?

The [instrumented pass](counts.csv) totals 16 requests per row. These are the observations per 64 KiB request. Both versions started the body clock once and made nine transport reads. The final zero returned from known completion uses no clock sample.

| Destination | Reads returning data | Parent elapsed checks | Candidate elapsed checks |
|---|---:|---:|---:|
| Buffered handler | 0 | 1 | 1 |
| 8 KiB | 9 | 20 | 19 |
| 1 KiB | 65 | 132 | 75 |
| 256 B | 257 | 516 | 267 |

The first transport read returns the request head and the start of the body. Eight more reads require checking the budget before a possible wait. The candidate checks time once per data read before copying and twice around the handler. At 256 B this works out to 8 + 257 + 2 = 267.

## Reproduce

Use a checkout containing the [pinned revisions](compare.py) and a .NET 11 SDK. The [driver](compare.py) uses the [same harness, workload, order and window as the previous comparison](../pulls/README.md#how-we-isolate-the-cost). It builds a single application, validates every response and checks the counts in separate instrumented copies. The original application build is a source for the harness only. The measured libraries are [parent](https://github.com/davidfowl/wirelab/tree/777702d/src/csharp) and [candidate](https://github.com/davidfowl/wirelab/tree/9426e13/src/csharp). Repeats reuse the identical binaries. Stop other builds and benchmarks.

```sh
source env.sh
bench=bench/csharp/request_cost/buffered_clock
python "$bench/compare.py"                      # replay the committed CSV files
work=$(mktemp -d)
python "$bench/compare.py" --measure "$work/run"
```

We used .NET SDK 11.0.101 and runtime 11.0.1 on Linux x86-64, AMD EPYC 9V74 with a four-CPU quota, without pinning. The probe measures process CPU and calling-thread managed allocations for inline reads from memory. It cannot predict network throughput, latency under load or retained memory.
