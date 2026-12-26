[Performance experiments](../README.md) / [.NET 11 servers](.)

# How much CPU and allocation does the same GET cost?

The [seven-server experiment](../csharp/fields#how-do-the-seven-servers-compare-now) compares example applications. The Kestrel application routes through Minimal APIs and creates a new three-byte array for every GET. The C# application checks the target directly and fills a buffer. The two executables also use different garbage collector settings. Any of these differences could affect the comparison.

Here [one executable](Program.cs) starts either the public C# server or ASP.NET Core Kestrel in a fresh process. Both use server GC and disable tiered compilation. Both check the method and path directly, then return the same precomputed array with a fixed length. Kestrel uses a terminal request delegate with logging providers and the Server header disabled. The C# handler returns a public HttpResponse. Each server retains its own HTTP/1.1 processing, connection management, scheduling and default limits.

## What the driver checks

| GET | Handler work | Checks on every response |
| --- | --- | --- |
| `/control/links` | Set X-Label and two ordered Link fields, return three bytes | Label, Link order including a quoted comma, exact body `abc` |
| `/stored-body` | Return a shared 64 KiB array without metadata lookup or hashing | Every byte of 256 repetitions of the octets 0 through 255 |

The [loopback driver](../library.py) also checks HTTP/1.1 status 200, Date with one second of cache tolerance, a single matching Content-Length, absence of transfer coding and close placement. It permits combined Link values on Kestrel and checks the original field lines on C#. No request is pipelined. Every 64th request asks for close and waits for EOF. A failed check aborts the run.

One lane means one client process and one outstanding request. Four lanes use four client processes released together at a barrier, with the same total request count. The [runner](run.py) alternates which server starts first in each pair. Each trial includes warmup on fresh connections before measuring another batch.

## Reading the results

* **CPU** uses the Linux process clock across all server threads, including system time. It excludes the driver, startup and warmup. The report gives median and range across trials. It also computes the C# minus Kestrel difference within each pair before taking the median.
* **Allocated bytes** count managed allocation across all server threads via `GC.GetTotalAllocatedBytes(precise: true)`. A binary command over standard input samples the counter immediately before and after the timed interval. The snapshots run outside the CPU timer. The difference can include runtime work and the control channel. It excludes native allocations and does not measure retained memory.
* **Peak MiB** is the larger of Linux VmHWM and the final resident set size from smaps_rollup. The high-water mark includes startup, warmup and shared pages.
* **Latency** includes the round trip, client validation, initial connect and final EOF when applicable. The report takes the median of each trial's nearest-rank p50 and p99. **GET/s** includes dispatch to the client processes, the start barrier and collection of the timing samples. This closed-loop workload shares CPU with the servers. It cannot establish saturation capacity or tail latency under an external arrival rate.

## How did the byte reader change the results?

See the [follow-up measurements](reader) for the library-only comparison and a second Kestrel run. The original experiment below records the starting point.

## What did we measure before the change?

Across 16 paired trials the C# server used less process CPU in 14. The small response exposed a consistent cost. **Kestrel allocated about 221 managed bytes per GET and C# allocated over 1,150** in both concurrency settings. All eight 64 KiB pairs went the other way on allocation. The higher C# p99 for one lane at 64 KiB and four lanes at three bytes also deserves investigation. The CPU ranges overlap in three groups.

[Raw samples](results.csv) came from Linux x86-64, SDK 11.0.101 and .NET / ASP.NET Core 11.0.1. We pinned both load generation and the server to CPUs 3 and 4 with `taskset -c 3,4 python -m bench.paired.run`. Verification jobs ran on other CPUs in the same four-CPU-quota container. The processes shared a kernel and memory bandwidth. The results describe this run. They cannot establish a general speed ranking or production capacity.

4 pairs per workload, 1,024 warmups and 4,096 measured GETs per server process.

| Lanes | Body B | Server | CPU µs/GET [min–max] | Allocated B/GET | Peak MiB | GET/s | p50 µs | p99 µs |
| ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 3 | C# | 87.65 [69.84–123.97] | 1,173.8 | 51.72 | 10,698 | 82.2 | 446.4 |
| 1 | 3 | Kestrel | 138.57 [98.75–163.12] | 221.0 | 54.92 | 6,472 | 98.8 | 872.5 |
| 1 | 65,536 | C# | 152.43 [111.94–212.00] | 1,091.3 | 51.84 | 6,147 | 106.8 | 1303.5 |
| 1 | 65,536 | Kestrel | 168.74 [128.27–222.26] | 1,249.6 | 57.73 | 5,039 | 124.6 | 994.1 |
| 4 | 3 | C# | 43.46 [41.64–101.52] | 1,154.5 | 51.88 | 18,370 | 137.4 | 1230.8 |
| 4 | 3 | Kestrel | 61.88 [60.32–66.02] | 221.5 | 55.06 | 15,720 | 181.7 | 1049.9 |
| 4 | 65,536 | C# | 67.00 [64.29–72.33] | 1,070.3 | 52.01 | 13,598 | 206.1 | 1392.7 |
| 4 | 65,536 | Kestrel | 102.91 [99.27–180.53] | 1,302.3 | 57.92 | 9,592 | 293.2 | 2421.3 |

| Lanes | Body B | Median paired C# minus Kestrel CPU µs/GET | C# lower CPU | C# allocated less |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 3 | -42.26 | 4/4 | 0/4 |
| 1 | 65,536 | -27.09 | 3/4 | 4/4 |
| 4 | 3 | -18.12 | 3/4 | 0/4 |
| 4 | 65,536 | -35.44 | 4/4 | 4/4 |

The [C# library at 66fa798](https://github.com/davidfowl/wirelab/tree/66fa798/src/csharp) in the benchmark was byte-identical to the one in the server checks. Its SHA-256 was `c87287ef114832f09c3f80f0266e183c6bceb3d0416e90d577cb7ea453b3ee9d`. The next measurement should separate allocations for parsing, application fields and suspended reads. Preserve the small and large workloads when testing each change.

## Repeat on Linux

Use the [pinned SDK](../../global.json) and matching ASP.NET Core runtime. From the repository root run the following commands.

```sh
dotnet build bench/paired -c Release
python -m unittest bench.test_library bench.paired.test_report
python -m bench.paired.run --trials 2 --warmup 4 --rounds 4 > /tmp/paired-smoke.csv
python -m bench.paired.report /tmp/paired-smoke.csv
python -m bench.paired.run > /tmp/paired.csv
python -m bench.paired.report /tmp/paired.csv
```

The default run uses four pairs per workload. The warmup and measured counts are total connections across lanes. Defaults of 16 and 64 give 1,024 warmup and 4,096 measured requests per process, or 131,072 measured responses across the full matrix. The smoke run checks the harness only. The [report](report.py) rejects missing partners, duplicate trials, incorrect launch order, invalid counters and inconsistent sample sizes.

## Compare two C# revisions

Use the same probe, runtime settings and client checks on both builds. To isolate a library change, copy the probe directory and replace only Http11.dll with the baseline assembly. This example uses the revision that introduced the benchmark.

```sh
out=$(mktemp -d)
git archive 0c8c107 global.json src/csharp | tar -x -C "$out"
dotnet build "$out/src/csharp/Http11" -c Release -o "$out/library"
dotnet build bench/paired -c Release -o "$out/after"
cp -R "$out/after" "$out/before"
cp "$out/library/Http11.dll" "$out/before/"
sha256sum "$out/before/Http11.dll" "$out/after/Http11.dll"
python -m bench.paired.run --before "$out/before/Paired.dll" --after "$out/after/Paired.dll" > "$out/revisions.csv"
python -m bench.paired.report "$out/revisions.csv"
```

The two paths must be in separate directories. The runner checks that the probe DLL, runtime configuration and dependency manifest match byte for byte. Both use the C# handler and require the original Link and X-Label field lines. Odd trials start with the baseline and even trials start with the revision. The report computes CPU changes as **after minus before** within each pair. A negative change means the revision used less CPU. The allocation count compares total managed bytes over the same number of validated responses.
