[Benchmarks](../README.md) / .NET 11

# Measuring a request with BenchmarkDotNet

Run from the repository root. The first command uses three warmup iterations and three measurement iterations for a quick check. For decisions use the second command, repeat with the launch order reversed and compare the distributions.

```sh
source env.sh
cd bench/dotnet
dotnet run -c Release -- --filter '*' --job short --exporters json
dotnet run -c Release -- --filter '*' --exporters json
```

This standalone project pins BenchmarkDotNet 0.16.0-preview.2 because 0.15.8 failed to recognize .NET 11 during SDK validation. The library and the [allocation probe](../csharp) have no dependency on BenchmarkDotNet. Generated logs, CSV, Markdown and requested JSON reports go to `BenchmarkDotNet.Artifacts/` beneath the working directory.

[Request header capacity](header_capacity) compares list growth with counting already buffered field lines. The [two-byte follow-up](header_capacity/single) saved about 47 bytes per GET on sockets. Four-client latency kept it out of the server.

[Borrowed chunks](borrowed-chunks) measures how much pooled storage 1,000 paused writers hold and times the same code with immediate writes.

## What counts as one operation?

One invocation serves a connection with 64 serial HTTP/1.1 requests. The last response closes the connection. `OperationsPerInvoke` is 64, so **Mean** is elapsed time per request and **Allocated** is managed bytes per request from `MemoryDiagnoser`. Neither measures resident memory or CPU time. The [loopback comparison](../csharp/scans#what-happened-on-a-socket) measures server CPU, process memory and client latency separately.

The [shared transport](../csharp/Exchange.cs) prepares request and expected response bytes outside the timed region. Each request goes through the public server API, handler and response writer. The timed work includes validating the method, path, authority, fields, response status, Date syntax, body and completion. Reads and writes complete inline. A partial exchange, unexpected suspension or wire mismatch fails the run. The allocation probe's per-phase GC sampling is disabled for these runs.

| Workload | Difference from the short GET |
| --- | --- |
| `links` | Control with two Link response fields |
| `wide` | 4 KiB incoming value |
| `many` | 50 additional fields |
| `split` | One byte delivered per read |
| `long-name` | 4 KiB field name |
| `long-target` | 4 KiB origin-form target |
| `escaped` | 128 percent escapes |
| `absolute` | Absolute URI with a query |
| `long-reply` | 4 KiB outgoing value |

## Request field names

[FieldNameBenchmarks](field-names) compares common names with extension names of equal length. It includes a Host-only control and a chunked upload. Run it separately with `--filter '*FieldNameBenchmarks*'`.

## Response status

[One UTF-8 prefix for 200](status_prefix) checks all 400 final status
codes through the public server and times small and large 200 responses.
The compiled writer check covers the shared prefix in the shipping build.

## Response trailers

[TrailerBenchmarks](trailers) measures the declaration and suffix with one, repeated, distinct and long names. It also checks the cost of validating trailers when the client declines them. Use the filter `'*TrailerBenchmarks*'` to run these separately.

## Compare another revision

Use the same benchmark code on both sides. To compare against the pre-scan library, run the following from the repository root with the environment above. The environment variable selects the other project for both the runner and BenchmarkDotNet's generated build. The other library must expose the same public API.

```sh
base=$(mktemp -d)
git archive a103b53 global.json src/csharp | tar -x -C "$base"
cd bench/dotnet
Http11Project="$base/src/csharp/Http11/Http11.csproj" \
  dotnet run -c Release -- --filter '*' --job short --exporters json --artifacts "$base/results"
```

Compare the two reports by workload. Record the SDK, runtime, hardware, job and build revisions. Short jobs on shared machines can have large errors. Use them to spot inputs worth measuring again.

## First run against the scalar implementation

We used the short job above with SDK 11.0.101, runtime 11.0.1 and `DOTNET_PROCESSOR_COUNT=2` on a shared Linux AMD EPYC 9V74 host. The [span library](results/9a782ac.json) ran first and the [earlier library](results/a103b53.json) second. Each JSON export includes the individual measurements. The benchmark source was identical in both jobs.

| Workload | Scalar µs | Span µs | Scalar B | Span B |
| --- | ---: | ---: | ---: | ---: |
| absolute | 2.590 | 2.391 | 920 | 888 |
| escaped | 5.423 | 4.146 | 2432 | 2432 |
| links | 2.468 | 2.395 | 672 | 672 |
| long-name | 14.346 | 5.423 | 8928 | 8928 |
| long-reply | 6.559 | 2.326 | 672 | 672 |
| long-target | 18.245 | 6.521 | 8832 | 8832 |
| many | 17.582 | 14.729 | 6288 | 6288 |
| split | 3.175 | 3.463 | 672 | 672 |
| wide | 4.779 | 5.966 | 8920 | 8920 |

The times are medians of three measured iterations per workload. Several error intervals are wider than their means. Use these results to check the harness. The long name, outgoing value and target also improved in the [earlier alternating trials](../csharp/scans). Managed bytes per operation match that probe to the nearest byte for every row. Only absolute URIs changed allocation, saving 32 bytes per request.

## Did the two slower cases repeat?

The [scalar library](results/a103b53-repeat.json) ran first this time, followed by the [span library](results/9a782ac-repeat.json). Use the same project selection as above and run this command once per library, giving each a separate artifact directory.

```sh
out=$(mktemp -d)
dotnet run -c Release -- --filter '*wide*' '*split*' \
  --iterationCount 10 --warmupCount 5 --launchCount 1 --exporters json \
  --artifacts "$out"
```

Each cell shows the median elapsed µs per request and the full range of ten measured iterations from one process.

| Workload | Scalar | Span |
| --- | ---: | ---: |
| split | 3.378 (2.868–3.862) | 5.231 (3.792–6.464) |
| wide | 7.845 (5.066–10.321) | 7.091 (4.518–8.136) |

The wide result reversed. One-byte reads were slower again. Allocation stayed at 672 B for split and 8,920 B for wide on both builds. The [earlier alternating CPU measurements](../csharp/scans#does-a-slowdown-repeat) did not find a consistent split penalty. These jobs measure elapsed time on a shared host with default tiering. Ten iterations in one process do not replace independent launches. Treat the split result as a possible regression until repeated on a quiet machine with alternating launches.

[Independent launches](split) measured both builds with default tiering and with tiering disabled. Under default tiering the span build was slower for split on both CPU and elapsed time in six of eight pairs. The full-request control slowed down too. The data do not establish a cost specific to fragmentation or guarantee parity.
