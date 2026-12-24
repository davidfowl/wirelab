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
