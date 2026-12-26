# Does the deadline cost grow with the number of reads?

The [earlier experiment](../steady/README.md#what-about-streaming-and-the-clock) found higher CPU on streaming uploads in eight groups with tiered compilation off. Each request used the same destination size. A cost paid once per connection could have produced that pattern too.

**Yes, on this workload.** With 16 requests per connection and nine transport reads per upload, the deadline change added a median **74.8 ns of CPU per additional data read** under default tiering. With tiering off the estimate was **100.3 ns**. Changing the size of the slice the handler offers the reader exposed a cost we could barely distinguish at 8 KiB.

## What changed

Each entry is the median of eight paired changes in process CPU per request, in microseconds. Positive means the version with the elapsed-time check used more CPU. We compare each pair before taking the median.

| Handler | Default tiering | Tiering off |
|---|---:|---:|
| Buffered control | +0.089 | −0.241 |
| 8 KiB slice | +1.486 | +0.476 |
| 1 KiB slice | +6.132 | +6.121 |
| 256 B slice | +20.093 | +25.020 |

The primary comparison uses 256 B versus 8 KiB. Each gap below measures how much the estimate varied across two launches of **identical** code. The last column counts groups where the increase exceeded both gaps for that group. Values are ns per additional data read.

| Tiering | Slice versus 8 KiB | Change | Signal gap | Clock gap | Higher | Above both gaps |
|---|---|---:|---:|---:|---:|---:|
| Default | 256 B | +74.792 | 11.104 | 14.458 | 8/8 | 6/8 |
| Off | 256 B | +100.312 | 13.988 | 22.063 | 8/8 | 8/8 |
| Default | 1 KiB | +79.056 | 24.493 | 38.609 | 8/8 | 8/8 |
| Off | 1 KiB | +100.745 | 28.102 | 32.632 | 8/8 | 8/8 |

Managed allocation stayed at 739 bytes per streamed request on Signal and 740 on Clock at every width. Buffered requests used 66,395.5 and 66,396.5 bytes respectively. The difference agrees with the [earlier 16 bytes per connection](../README.md#managed-bytes-per-request) spread across 16 requests. These are calling-thread allocation counts. They say nothing about retained memory.

**Limits.** The selected window still recorded JIT activity in 18 of 32 processes with default tiering and zero of 32 with tiering off. Including all [6,144 intervals](samples.csv) gives +58.0 and +100.0 ns per extra read respectively in the primary comparison. The result isolates a cost that grows with read count in these two builds. It includes any changes in generated code, branches and scheduling. Dividing by two would not establish the cost of one clock instruction. The probe measures in-memory CPU. Real socket latency and throughput need separate measurements.

## Where the calls happen

A handler reads a 64 KiB POST from the same in-memory transport in each run. Change only the size of the slice passed to `ReadAsync`. The transport still supplies **nine reads**. The first 8 KiB also holds the request head, pushing the last few bytes of the body into a ninth read. The handler asks for the last bytes and then makes one more call that returns zero.

| Handler | Calls returning data | Calls returning zero | Transport reads | Clock starts | Elapsed checks |
|---|---:|---:|---:|---:|---:|
| Buffered | 0 | 0 | 9 | 1 | 1 |
| 8 KiB | 9 | 1 | 9 | 1 | 20 |
| 1 KiB | 65 | 1 | 9 | 1 | 132 |
| 256 B | 257 | 1 | 9 | 1 | 516 |

These are [measured counts](counts.csv) per request in a separate build of [Clock](https://github.com/davidfowl/wirelab/tree/b0b11ad/src/csharp). Each CSV row totals 16 requests. [Signal](https://github.com/davidfowl/wirelab/tree/c1c3f12/src/csharp) had identical read counts and no body clock observations. Both use timer cancellation.

[The wire reader](https://github.com/davidfowl/wirelab/blob/b0b11ad/src/csharp/Server.cs#L241-L271) checks time before and after asking for available payload, even if the relevant bytes are already buffered. Two more checks surround [handler dispatch](https://github.com/davidfowl/wirelab/blob/b0b11ad/src/csharp/Server.cs#L542-L554) and [completion](https://github.com/davidfowl/wirelab/blob/b0b11ad/src/csharp/Application.cs#L66-L77). The [final zero](https://github.com/davidfowl/wirelab/blob/b0b11ad/src/csharp/HttpRequestBody.cs#L48-L64) uses the known end of a fixed-length body. It never reaches the wire reader.

## How we isolate the cost

The driver builds the [same application](../run.py) once for all timed runs. It checks the hashes of the application and runtime files and swaps in each pinned library. For counters it compiles separate copies. During timing, the application validates every byte, checks the empty 200 response and releases the next request only after that response. Reads finish inline. Each interval serves 64 connections of 16 requests, or 64 MiB. Neither connection count nor transport read count depends on the destination slice.

The [plan recorded before timing](https://github.com/davidfowl/wirelab/issues/26#issuecomment-8051461400) compares the extra CPU for 248 additional data reads. An additive cost per connection or per request cancels in the first subtraction.

1. For each process and width, take median CPU per request over the final 12 trials. Compute CPU in microseconds as `cpu_ticks / (10 × requests)`.
2. Within the same process subtract the 8 KiB result from the 256 B result. Divide by 248. Repeat with 1 KiB and 56 extra reads as a secondary check.
3. Within each group, average the two launches of Clock and subtract the average of the two launches of Signal. Each library's control gap is the absolute difference between its two launches for the same calculation.
4. Report the median of the eight group differences for each tiering mode. Count how often the difference exceeds both gaps in its own group. The gaps describe run variation and have no statistical guarantee.

[Two synthetic controls](test_report.py) put a 16 µs surcharge per connection on Clock and a fixed offset on the second launch of each library. The estimate must be zero. Adding another 50 ns per data read must produce 50 ns at both slice sizes.

Each process starts with 256 warmup requests per handler and width. Default tiering runs 32 trials and disabled tiering runs 16. Each trial includes all four workloads in rotating order. Each group launches four fresh processes sequentially in balanced order. We retain all intervals and show the full-run comparison alongside the primary window in [the report](report.py).

## Reproduce

Use a checkout with [the pinned history](../run.py) and stop other builds and benchmarks. We used .NET SDK 11.0.101, runtime 11.0.1, Linux x86-64, AMD EPYC 9V74 with a four-CPU quota and no CPU pinning.

```sh
source env.sh
bench=bench/csharp/request_cost/pulls
python "$bench/test_report.py"             # attribution controls
python "$bench/report.py"                  # committed counts and trials
work=$(mktemp -d)
python "$bench/measure.py" "$work/run"     # new builds and all 64 processes
python "$bench/report.py" "$work/run"
```

For the [publication rule](../../../../spec/TEARDOWN.md#can-the-last-byte-be-too-late-before-the-timer-fires), run the following separately.

```sh
dotnet build verification/inspect -c Release
python evidence/check-request-deadline.py
```

The original passed 12 cancellation and 45 controlled clock schedules. Removing either cancellation guard failed three matching schedules and its Lean check. Allowing equality failed 15 schedules. Ignoring elapsed time failed 30. These include chunk data and trailers. Only fixed-length uploads enter the CPU measurement.
