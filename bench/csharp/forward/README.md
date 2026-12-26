# How much does one GET through a proxy cost?

The [peer](../../forward.py) checks every byte of a single outstanding request on a reused TCP connection. The [client process](../ForwardProbe.cs) constructs a fresh public request on each call. Both implementations send exactly the same request and receive a bodyless 204. The peer runs separately. This measures the client exchange including socket scheduling, object creation and reply parsing.

```sh
dotnet build bench/csharp -c Release
python -m bench.forward
```

Six pairs alternate order. Each process warms up with 4,096 exchanges then measures 16,384 more. [Initial run](initial.csv) on Linux x64 with SDK 11.0.101, runtime 11.0.1 and tiered compilation disabled. Medians below use the per-process totals divided by the measured request count. Peak RSS includes startup and warmup.

| Client | Allocated bytes / GET | CPU µs / GET | Wall µs / GET | Peak RSS MiB |
| --- | ---: | ---: | ---: | ---: |
| Http11 | 2,078 | 89.43 | 61.42 | 53.83 |
| SocketsHttpHandler | 870 | 87.56 | 58.60 | 57.28 |

The initial client allocated over twice as much on every pair. CPU varied from 72.90 to 118.22 µs per GET for Http11 and 81.15 to 102.47 for the reference. A lower process high-water mark does not imply less allocation.

The reference uses HttpMessageInvoker with a cached URI, redirects and cookies disabled, and a fixed WebProxy. The project uses an already connected stream, a path and an authority. Only the reference manages a pool. Only the project sets a per-exchange timeout. The benchmark excludes connection setup and the proxy's upstream side. There is no TLS, contention study, payload or slow peer. CPU is process time across threads and can exceed elapsed time. Each wall figure is a run average, not a latency percentile.

## What if the internal awaiters can be reused?

The first run showed a large allocation gap. We changed three internal operations in [ClientWire.cs](../../../src/csharp/ClientWire.cs) to use the .NET pooling builder for ValueTask. The exchange, final-head loop and reply reader each have one consumer that awaits the operation exactly once. No application receives those internal ValueTasks. A future change that stores, fans out or retries an await must revisit this assumption. Request and response data, cancellation sources and the public API keep their existing ownership.

We repeated **all three builds together** using every permutation of the three process launch orders. Each group uses the same warmup and measured counts as the initial experiment. [Raw measurements](pooled.csv) give the following medians.

| Build | Allocated bytes / GET | CPU µs / GET | Wall µs / GET | Peak RSS MiB |
| --- | ---: | ---: | ---: | ---: |
| Before, [c4d7382](https://github.com/davidfowl/wirelab/tree/c4d7382) | 2,169 | 114.55 | 100.81 | 53.87 |
| Pooled | 1,739 | 103.28 | 78.57 | 53.82 |
| SocketsHttpHandler | 871 | 102.24 | 75.12 | 57.25 |

Managed allocation fell in six of six groups. The median fell **19.8%**. The reference still allocated about half as much. CPU and wall time improved against the earlier build in five groups. In group two, CPU went from 90 to 174 µs per GET. Timing varies too much here to declare a winner. Async completion can happen inline or after suspension. The measurements do not record which path ran.

Reproduce from the repository root in a .NET 11 environment with a fresh temporary directory. The baseline DLL needs its adjacent runtime files.

```sh
baseline=$(mktemp -d)
git archive c4d7382 | tar -x -C "$baseline"
(cd "$baseline" && dotnet build bench/csharp -c Release)
dotnet build bench/csharp -c Release
python -m bench.forward --baseline "$baseline/bench/csharp/bin/Release/net11.0/AllocationProbe.dll"
dotnet run -c Release --project tests/library/csharp -- client
```

The [isolation test](../../../tests/library/csharp/ClientChecks.cs) forces suspension, interleaves successful exchanges with cancellation and checks earlier responses after subsequent completions. This checks externally visible ownership. The runtime's reuse policy and pool implementation are trusted.
