[BenchmarkDotNet](../README.md) / Request field names

# How much does recognizing a field name save?

[The reader](../../../src/csharp/Server.cs) matches eleven complete ASCII names against UTF-8 literals, ignoring case. The length selects possible names. An exact match reuses a lowercase string. All other names go through token validation and a single lowercase conversion, including `Host-X`. No peer-supplied text is interned. Values still need independent storage because a handler may outlive the receive buffer. Incoming field values can contain opaque bytes, so a blanket UTF-8 decode would change the API.

[The benchmark](../FieldNameBenchmarks.cs) drives the public server through 64 requests on a persistent in-memory transport, checks the handler's fields and checks every response. The host control has only Host. The common case adds Accept, User-Agent, Accept-Encoding and Accept-Language. The extension control uses four unknown tokens with the same lengths and values. The chunked POST also measures replacing the allocating `string.Split` with range enumeration on a character span.

The table gives managed bytes per request and median elapsed microseconds per request, shown as old → new in both launch orders. Both pairs reported the same allocation figures.

| Workload | Old B | New B | Saved B | Old ran first (µs) | New ran first (µs) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `chunked` | 664 | 576 | 88 | 1.59 → 2.67 | 1.77 → 1.99 |
| `common` | 872 | 672 | 200 | 2.01 → 1.77 | 1.97 → 2.01 |
| `connection-te` | 536 | 456 | 80 | 1.62 → 1.95 | 1.58 → 1.55 |
| `extensions` | 872 | 872 | 0 | 2.33 → 2.17 | 2.02 → 2.29 |
| `host` | 384 | 384 | 0 | 1.21 → 1.58 | 1.14 → 1.37 |

The common fields save 200 B per request. Neither control changed allocation. Host-only and chunked had higher median elapsed time in both short comparisons. We followed up on those two cases because elapsed time on this shared host also changes with scheduling and tiering.

The short reports in launch order are [b80abd6](a506c3f.json), [3fddb28](23b5ceb.json), [3fddb28 repeat](23b5ceb-repeat.json) and [b80abd6 repeat](a506c3f-repeat.json). The driver used SDK 11.0.101 and runtime 11.0.1 with normal scheduling priority. These measurements start after the [trailer change](../trailers), so the savings here only reflect the reader changes.

## Did the slower times repeat?

We used the [independent launch runner](../split) on Linux, pinned to CPU 2. The two builds use the same benchmark driver. The runner calls the old library `scalar` and the new one `span`. Both already use spans. For each tiering mode we ran eight pairs, alternating which build ran first. Each process measured both workloads, with 196,608 requests per workload after warmup. Each measurement includes the driver and its assertions. Linux process CPU time includes GC and compilation. The host was shared and an outbound proof job ran on CPU 0 during part of the experiment.

Before this repeat we [set the same threshold](https://github.com/davidfowl/wirelab/issues/149) as the earlier split-read comparison. For each case and tiering mode, investigate a slowdown if both CPU and elapsed time rise in at least seven of eight pairs and both median paired increases exceed 5%. The threshold flags repeatable large changes. It cannot rule out smaller costs.

[All 32 launches](runs.csv) reproduced the allocation figures. The table shows median paired percentage changes. A positive number means the new build used more time. The last column counts pairs where both times increased.

| Tiering | Request | CPU | Elapsed | Slower on both |
| --- | --- | ---: | ---: | ---: |
| Default | Chunked | −10.2% | −10.2% | 2/8 |
| Default | Host only | +4.4% | +3.2% | 5/8 |
| Disabled | Chunked | −1.6% | −2.0% | 2/8 |
| Disabled | Host only | 0.0% | −1.2% | 3/8 |

The chunked slowdown from the short jobs did not repeat. The Host-only result remains a possible regression, especially with default tiering. Neither case crossed the threshold. The observer window was 1.031 to 1.227 times the measured iteration time and included two cgroup throttling periods across the run. These are in-process costs. A socket workload can have a different result.

## What checks the match?

[The field tests](../../../tests/library/csharp/FieldNameChecks.cs) check the eleven spellings, similarly named extensions, case preservation in values, opaque bytes, fixed bodies and chunked bodies at one-byte and full reads. The [Lean model](../../../lean/FieldValue.lean) permits any list of known names, including a list selected by length. Returning an exact match or falling back to ASCII folding gives the same normalized name. It assumes a correct comparison and that each branch returns the literal it compared. It does not extract the C# switch. The [control](../../../evidence/check-buffered-line.py) changes Host equality to a prefix check in both the model and a temporary .NET build. The model fails the distinction theorem and the altered library fails specifically on `Host-X`.

## Reproduce on Linux

Use the runner from this checkout. Pick an available logical CPU. Run from the repository root with .NET 11. The short comparison used the in-process BenchmarkDotNet flags below, first in the order shown and then in reverse. The paired runner uses its own fixed invocation count, includes all six measurement iterations and sets `DOTNET_PROCESSOR_COUNT=2`.

```sh
set -eu
source env.sh
repo=$PWD
work=$(mktemp -d)
mkdir "$work/new"
git archive b80abd6 global.json src/csharp | tar -x -C "$work"
git archive 3fddb28 global.json src/csharp bench/csharp/Exchange.cs bench/dotnet | tar -x -C "$work/new"
dotnet build "$work/src/csharp/Http11" -c Release -p:AllowUnsafeBlocks=false
dotnet build "$work/new/bench/dotnet" -c Release -p:AllowUnsafeBlocks=false
cp -r "$work/new/bench/dotnet/bin/Release/net11.0" "$work/span"
cp -r "$work/span" "$work/scalar"
cp "$work/src/csharp/Http11/bin/Release/net11.0/Http11.dll" "$work/scalar/"
(
  cd "$work"
  for build in scalar span span scalar
  do
    dotnet "$build/Http11.Benchmarks.dll" --filter '*FieldNameBenchmarks*' \
      --inProcess --warmupCount 3 --iterationCount 5 --iterationTime 150 \
      --exporters json --artifacts "$(mktemp -d)"
  done
  taskset -c 2 python "$repo/bench/dotnet/split/run.py" --fields measured
)
python -m bench.dotnet.split.report --fields "$work/measured/runs.csv"
```
