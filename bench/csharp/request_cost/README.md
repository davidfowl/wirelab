# What did the C# request checks cost?

The [first comparison](../README.md#cost-of-checking-for-cancellation-after-a-read) found higher CPU in six of six pairs after [#19](https://github.com/davidfowl/wirelab/issues/19). We repeated the fixed 64 KiB POST with two launches of the same build in each group. **The streaming slowdown did not repeat consistently.** With tiering off and one request per connection, only one of eight groups used more CPU after #19. The increase in that group was smaller than the gap between identical launches.

We also tested the [elapsed-time check](https://github.com/davidfowl/wirelab/issues/22). The earlier [16 extra managed bytes per request](../README.md#cost-of-the-elapsed-time-check) became one extra byte when 16 requests shared a connection. This distinction matters for a server that supports keep-alive.

For buffered uploads, the [hosted probe](hosted/#what-does-the-handler-wrapper-cost) separates the cost of starting a connection from the cost of keeping a request charged through cancellation.

## CPU per request

Each row summarizes groups of four processes. Values are medians of **within-group differences** in microseconds per request. A positive change means more CPU. Counts show how often CPU rose. The control column gives the median absolute difference between two launches of the same binary.

| Requests per connection | Tiering | Handler | #19 change | Higher | #22 change | Higher | Control gap |
|---:|---|---|---:|---:|---:|---:|---:|
| 1 | Off | Streaming | −1.600 | 1/8 | +0.981 | 6/8 | 2.100 |
| 1 | Off | Buffered | −0.034 | 4/8 | +2.852 | 6/8 | 5.938 |
| 1 | Default | Streaming | −2.874 | 4/8 | −1.262 | 4/8 | 3.961 |
| 1 | Default | Buffered | +0.745 | 5/8 | +4.047 | 4/8 | 15.065 |
| 16 | Off | Streaming | +0.173 | 2/4 | +0.576 | 3/4 | 0.929 |
| 16 | Off | Buffered | +0.615 | 3/4 | −0.304 | 1/4 | 3.137 |
| 16 | Default | Streaming | +10.468 | 3/4 | +10.489 | 3/4 | 10.679 |
| 16 | Default | Buffered | +16.738 | 4/4 | +14.238 | 3/4 | 14.252 |

For each handler, take the median of five trials per process. Average the Signal and Repeat medians within the group. Subtract Base from that average for #19 and subtract the average from Clock for #22. The two estimates share a measurement. The control gap describes run variation and gives no statistical confidence bound.

In the original streaming configuration, comparing Signal alone to Base gave three increases in eight groups. Repeat alone gave zero. For #22, three of the six increases exceeded their own group's control gap. These data cannot establish either a speedup or zero overhead.

One case merits further measurement. With 16 requests and default tiering, buffered CPU rose in all four groups after #19. Only two increases exceeded their group's control gap, which reached 57.161 µs. With tiering disabled, none exceeded it. A longer run that separates startup and tier promotion from steady-state work could clarify this. The results give no reason to weaken the cancellation or deadline checks.

## Managed bytes per request

| Requests per connection | Handler | Base | Signal and Repeat | Clock |
|---:|---|---:|---:|---:|
| 1 | Streaming | 1,264 | 1,264 | 1,280 |
| 16 | Streaming | 739 | 739 | 740 |
| 1 | Buffered | 66,928 | 66,928 | 66,944 |
| 16 | Buffered | 66,395.5 | 66,395.5 | 66,396.5 |

The difference between Clock and Signal was 16 bytes **per connection** in every group, for both handlers and both tiering settings. This is consistent with the [timestamp and timer reference on the connection](https://github.com/davidfowl/wirelab/blob/b0b11ad/src/csharp/Server.cs#L233-L234). We measured allocation totals. Identifying the allocating object directly would require an allocation trace.

## What did the compiler generate?

The x64 JIT produced these code sizes in bytes with tiering disabled. Each row covers the entire async state machine's `MoveNext`, including branches the benchmark may never take.

| Method | Base | Signal | Clock |
|---|---:|---:|---:|
| Session | 10,433 | 10,463 | 10,528 |
| ReadRequestAsync | 809 | 839 | 867 |
| Pump | 1,538 | 1,538 | 1,551 |
| PayloadAvailable | 2,186 | 2,186 | 2,189 |

Both `Session` and `ReadRequestAsync` grew by 30 bytes after #19. Each listing gained one call site for the cancellation throw helper. After #22 each has two call sites for `CheckBodyClock`. These static counts cannot tell us how many calls ran or what they cost.

## What changed between runs?

Each process loads the same application DLL with a different `Http11.dll`. The benchmark uses the first workload from [RequestProbe](../RequestProbe.cs), a fixed-length 64 KiB POST followed by an empty 200. The handler scans all bytes. The transport checks the status, date, framing and whether the last response closes. All operations must finish inline.

| Label | Revision | What it measures |
|---|---|---|
| Base | [1e46568](https://github.com/davidfowl/wirelab/commit/1e46568) | Before #19 |
| Signal | [c1c3f12](https://github.com/davidfowl/wirelab/commit/c1c3f12) | Cancellation sampled after successful input, before publication |
| Repeat | Same file as Signal | Run-to-run variation in a fresh process |
| Clock | [b0b11ad](https://github.com/davidfowl/wirelab/commit/b0b11ad) | #22 adds elapsed-time checks and tracks the body clock |

The Signal source tree under `src/csharp` is identical to e33088d, the baseline for the [previous clock comparison](../README.md#cost-of-the-elapsed-time-check). The application DLL had SHA-256 `85f5fd6121ec156540d0ca305bcbc70359f09ec8453d4adbb27200fc07f67285` for all four labels in this run. The [code listing summary](codegen.csv) records the three library hashes.

Each group runs four fresh processes sequentially. A balanced order rotates the four labels through all four positions. Every label immediately follows each other label once within a block of four groups. The driver alternates whether ordinary or disabled tiering runs first. Within each process the handlers alternate which runs first across five trials. A measurement comprises 4,096 requests or 256 MiB of request content.

The default tiering runs include JIT work. Process CPU also includes GC and all other process threads. Managed allocation counts only the calling thread. Neither measurement includes network I/O, stalled reads or concurrent clients.

For the reuse control, one call to `ServeConnectionAsync` serves 16 requests in sequence. The transport presents the next request only after validating the previous response. Each handler warms up for 16 connections in both configurations. That is 16 versus 256 warmup requests. The reuse control ran last. Compare revisions **within** each batch size. Warmup and run order also vary between sizes.

## Reproduce

Use a checkout with all three revisions available, .NET SDK 11.0.101 and runtime 11.0.1. Our Linux x86-64 run used an AMD EPYC 9V74 and a four-CPU quota without affinity pinning. Run from the repository root with other builds and benchmarks stopped.

```sh
source env.sh
dir=$(mktemp -d)
bench=bench/csharp/request_cost
python "$bench/run.py" "$dir" "$dir/samples.csv"
python "$bench/report.py" "$dir/samples.csv"
python "$bench/codegen.py" "$dir" > "$dir/codegen.csv"
```

The [driver](run.py) creates three isolated builds from Git archives. The [report](report.py) also accepts the [published measurements](samples.csv). It checks the matrix, order, request count and five trials per process and handler. It reports process ranges, paired changes and absolute differences between identical launches. To examine the generated instructions, open the three `.asm` files in the run directory. [Code inspection](codegen.py) runs separately after all timing measurements.
