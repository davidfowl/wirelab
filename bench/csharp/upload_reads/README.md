# How much does waiting for upload data allocate?

On .NET 11 the [streaming server](../../../src/csharp/HttpRequestBody.cs) saved **144 managed bytes per suspended application read** by pooling the async state of `ConsumeAsync`. A request that never suspended allocated the same amount on both builds.

| Suspensions per upload | Default builder, bytes | Pooled builder, bytes | Saved per upload |
|---:|---:|---:|---:|
| 0 | 1,120 | 1,120 | 0 |
| 1 | 2,808 | 2,664 | 144 |
| 8 | 5,944 | 4,792 | 1,152 |

The numbers include one connection, one HTTP request, one handler and one empty 200 response. Every measured trial gave the same allocation counts for each combination. Eight waits saved 19.4% of managed allocation in this workload. The first wait still suspends the handler and several other layers of the server.

## What changed?

[The probe](../UploadReadProbe.cs) feeds the public `HttpServer.ServeConnectionAsync` a fixed 8 KiB POST. It supplies a complete request head and exactly eight 1 KiB blocks. Each block has its own expected byte value. The handler checks the count, every byte, completion and a final zero read. The transport checks the response status, Date, connection closure and content length.

For a delayed block the transport waits for the server to register a continuation before returning the bytes. It counts both registrations and resumptions and fails if the measurement changes threads. The handler awaits every returned ValueTask exactly once. The runtime can recycle the state machine after the caller consumes the result. The application still owns its destination.

The [driver](run.py) builds two temporary copies of the same source. A removes the async builder attribute from ConsumeAsync. B keeps it. There are four groups of fresh processes per tier setting, alternating ABBA and BAAB. Each process measures zero, one and eight waits, warming up with 1,024 requests per mode, then taking five samples of 4,096 requests. The [480 samples](samples.csv) cover 1,966,080 measured requests. We used Linux x64, AMD EPYC 9V74, a shared four-CPU quota, SDK 11.0.101 and Release code at [5829d40](https://github.com/davidfowl/wirelab/commit/5829d40).

## Is it faster?

Median process CPU in microseconds per request, over 40 trials per cell, includes runtime work on other threads.

| Waits | Default tiering A | Default tiering B | Tiering off A | Tiering off B |
|---:|---:|---:|---:|---:|
| 0 | 41.14 | 35.45 | 10.24 | 8.83 |
| 1 | 61.29 | 53.56 | 14.95 | 13.54 |
| 8 | 88.56 | 81.56 | 26.37 | 27.22 |

The eight-wait CPU comparison changed direction when tiering was disabled. Under default tiering, taking each process median and comparing the two averages per group gave two increases and two decreases. We have no reliable speed result.

The allocation counter covers the calling thread. The same thread resumes every read. This experiment excludes sockets, scheduling on another thread, concurrent pool pressure, retained memory and network latency. It does not establish an RSS reduction or a production throughput improvement.

## Repeat

Run from the repository root with other benchmarks and builds stopped. The runner writes CSV to stdout and summaries to stderr.

```sh
source env.sh
python bench/csharp/upload_reads/run.py > ../scratch/upload-reads.csv
python bench/csharp/upload_reads/run.py bench/csharp/upload_reads/samples.csv
```

For the lifecycle checks, build `tests/library/csharp` in Release and run the `request-body`, `request-deadline`, `read-publication` and `metrics` commands on Checks.dll. These check the observable results, including cancelled or abandoned operations, without assuming how the runtime implements its pool.
