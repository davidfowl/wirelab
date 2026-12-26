[.NET server benchmarks](..) / [#180](https://github.com/davidfowl/wirelab/issues/180)

# Can we remove a temporary string without changing what the handler sees?

**64 fewer managed bytes per request** for one absolute URI with a query. Both BenchmarkDotNet pairs and all eight process pairs agreed. The candidate was slower on both CPU and elapsed time in five of eight pairs. It remains a private experiment.

```http
GET http://example.org/control/links?q=yes HTTP/1.1
Host: example.org

```

The [public API](../../../src/csharp/Messages.cs) gives handlers owned strings. The [current reader](../../../src/csharp/Target.cs) also materializes `/control/links?q=yes` on its way to returning `/control/links`. The [candidate](run.py) remembers the index of the first slash after the authority. When the path is empty this index points to the question mark or the end of the target. It validates the entire suffix as a span and finds the first question mark there. Only the final path needs to be copied from the original string. A queryless origin-form request can still reuse the original. The 64-byte saving depends on this URI's length.

## Which strings survive the next request?

For [RFC 9112 §3.2.2](https://www.rfc-editor.org/rfc/rfc9112#section-3.2.2), absolute-form supplies the authority even if Host differs. The [separate checks](Check.cs.in) exercise ten cases including a distinct Host, escaped delimiters, an empty path, an empty query and another question mark inside the query. Each pair arrives whole and one byte at a time. The handler compares Target, Authority, Path and QueryString before and after yielding. The test checks both retained requests after connection completion. Each build passed 20 connections and 40 replies. The timing workload does not access QueryString, whose getter can allocate independently.

## Measurements

Both arms use [one driver](results/builds.json) and swap the Release library. A call to [ServeConnection](../Program.cs) validates 64 requests and replies on a persistent in-memory connection. Each cell gives managed bytes and median elapsed µs per request over five untrimmed workload iterations. BenchmarkDotNet 0.16.0-preview.2 ran in process with three warmups, five 150 ms target iterations and default runtime tiering.

| Workload | [Stock](results/1-stock.json) | [Span](results/2-span.json) | [Span](results/3-span.json) | [Stock](results/4-stock.json) |
|---|---:|---:|---:|---:|
| Absolute with query | 888 / 1.878 | 824 / 2.194 | 824 / 2.903 | 888 / 1.908 |
| Links | 672 / 1.865 | 672 / 1.319 | 672 / 2.823 | 672 / 1.909 |
| Escaped path | 2,432 / 3.887 | 2,432 / 4.739 | 2,432 / 5.810 | 2,432 / 4.322 |
| Long target | 8,832 / 4.678 | 8,832 / 7.679 | 8,832 / 10.554 | 8,832 / 10.091 |

The [process comparison](results/CPU.jsonl) disabled tiering and alternated the first arm across eight pairs. Each process ran all four cases in the same order with a 64-request setup check, 4,096 warmup requests and 16,384 measured requests per case. The [sampler](Sample.cs.in) measures process CPU, elapsed time and current-thread allocations around synchronous exchanges. Changes are paired medians relative to stock. Positive values mean the candidate took longer.

| Workload | CPU | Elapsed | Slower on both | Thread bytes stock → span |
|---|---:|---:|---:|---:|
| Absolute with query | +11.1% | +8.5% | 5/8 | 887.88 → 823.88 |
| Links | +24.5% | +25.0% | 4/8 | 671.88 → 671.88 |
| Escaped path | +9.6% | +9.6% | 5/8 | 2,431.88 → 2,431.88 |
| Long target | +17.1% | +17.0% | 5/8 | 8,831.88 → 8,831.88 |

Median process peak working set moved from 69.82 to 69.93 MiB including startup. No row reached the [earlier threshold](../field-names) of seven slower pairs on both metrics and both increases above 5%. All four medians moved against the change. Repeat with less contention and an identical-binary control before a production decision. The other three workloads exercise the same code with an offset of zero. They control for allocation and can still see real CPU changes. No sockets, tail latency or speed ranking here. The target decisions under #134 and #135 remain separate.

Reviewer `observer_review` independently recomputed all 16 BenchmarkDotNet cells and the paired results from the raw files at [a22a2e0](https://github.com/davidfowl/wirelab/commit/a22a2e0). A follow-up should preserve the queryless origin-form fast path and compare the baseline with an identical copy.

## Replay

Capture at [eb3ba83](https://github.com/davidfowl/wirelab/commit/eb3ba83), Linux, SDK 11.0.101, runtime 11.0.1, shared host with concurrent builds and proofs. From the repository root, select an available CPU for the last command.

```sh
source env.sh
folder=bench/dotnet/absolute
python "$folder/report.py"
python "$folder/run.py" --check
out=$(mktemp -d)
DOTNET_PROCESSOR_COUNT=2 taskset -c 2 python "$folder/run.py" "$out/results"
```

The runner copies [Exchange.cs](../../csharp/Exchange.cs) and the benchmark project to a temporary directory. It inserts the sampling entry point into that copy only. A fresh capture requires the original slice expression. The checked-in data replays independently of the current server.
