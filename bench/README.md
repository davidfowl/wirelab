# HTTP/1.1 performance experiments

[**Server benchmark history**](history/RESULTS.md) · [Download medians](history/summary.csv) · [Record the next run](history#add-a-run)

The history keeps validated store GET trials by build, client count and warmup. It reports throughput, CPU per request, peak resident memory and latency. The other experiments below answer different questions.

## Run a benchmark

| Implementation | Runner | Measurement |
| --- | --- | --- |
| C# (.NET 11) | [BenchmarkDotNet](dotnet) | Elapsed time and managed allocations per checked request |
| Blood | [blood bench](blood/scans#native-blood-benchmark) | Validations per second, time and memory counters for five path inputs |
| Native Rattle | [Hyperfine](rattle/fields/hyperfine) and [per-width timings](rattle/fields) | Process CPU and elapsed time for a batch, then cost by response value width |
| C17 on Linux | [Four-sender store comparison](scale/README.md#measure-the-c17-port) | [Worker counts and nginx](scale/README.md#how-many-workers-help-with-four-senders), CPU per GET, p99 and [idle memory](scale/README.md#what-does-a-quiet-c-socket-retain) |

These experiments answer different questions. Use the [seven-server comparison](servers) to measure C#, Blood and Rattle on a shared workload. Keep short and long inputs separate because a change can help one and slow down the other.

## Application and socket measurements

[Live overload feedback](overload) compares fixed admission with CPU and memory triggers. Closing every connection cost more CPU and left no successful GETs in the sustained trials at a 0.2-core trigger.

[Deployment at 1,000 active connections](deployment) compares four .NET 11 publishing options with Blood, native Rattle and four-worker nginx on the same store workload.

[Live connections](live) checks event delivery, polling, duplex echo, backpressure and graceful stop. A separate reading client exposes the 30-second write deadline.

[Memory per connection](connection_ceiling) fills every protocol limit on many connections at once and compares C# with Blood.

[What TLS would cost](tls) compares rustls, OpenSSL and .NET for [our choice](../spec/TLS.md).

[Ten minutes of mixed traffic](soak) checks that a server gives back its memory, sockets, threads and body budget.

[Swapping versions under load](rollout) replaces a running server with another build and back, and accounts for every reply.

[Six paused readers](occupancy) measures CPU, RSS, scheduled latency and recovery for two concurrent streams on C#, Blood, native Rattle and Kestrel. Both runs include the driver's lateness.

[Matched server comparison](paired) runs the same two GET handlers against C# and Kestrel on .NET 11. It records server CPU, managed allocations, peak RSS, throughput and latency. The [byte reader comparison](paired/reader) found lower C# CPU in all 24 pairs with Kestrel. C# still allocated about three times as much per small reply. The increase in large-response p99 against the previous revision [reversed on a repeat run](paired/reader#does-the-64-kib-latency-increase-repeat).

[Native Rattle writes](rattle) compares three streaming modes before and after batching each chunk. A separate Linux trace counts the sends and timeout updates.

[Our clients beside HttpClient, Go and hyper](clients) measures CPU per request on one connection.

[Client proxy traffic](csharp/forward) compares .NET 11 allocations, CPU time, elapsed time and peak RSS against SocketsHttpHandler.

Start with the [seven-server comparison with one and four clients](servers) and [how we measure CPU, memory and latency](LIBRARY.md). The [three-store rerun](history/#does-every-get-exercise-the-same-application-work) checks how warmup affects the results. Both comparisons use the public libraries.

The [protocol fixture benchmarks](#protocol-fixtures) time standalone programs. Blood and Rattle use separate session loops for those programs. See the [application map](../src/#which-server-am-i-looking-at) before comparing results.

The [.NET 11 allocation study](csharp) separates request reading, handler execution and response writing. It includes the before and after socket measurements.

[Streaming server input](REQUEST-READERS.md) measures CPU and RSS for all three libraries during a drain. The [.NET allocation experiment](csharp#reading-a-request-body) compares buffered and incremental request handling at 64 KiB and 1 MiB.

[Switching protocols after a batch](SWITCHES.md) measures client CPU and resident memory for CONNECT and Upgrade in 42 fresh processes.

[Streaming client uploads](SOURCES.md) measures CPU and RSS between a 100 Continue grant and receipt of the request body in 60 fresh processes.

[Writing response bodies](WRITERS.md) compares the three native libraries and measures the .NET 11 callback against new and reused arrays.

[The .NET 11 writer investigation](csharp/writer_cost) separates library changes, handler allocations and socket scheduling with an identical-binary control.

[Streaming three bytes](STREAMING.md) measures server CPU and RSS for fixed, chunked and trailer-bearing response producers across the three public libraries.

[Large replies and many connections](scale) compare our servers with nginx, Go, Node and Kestrel at 1 MiB and at 1,000 open connections.

[Garbage collector settings](csharp/collector) compares workstation and server GC on the C# store and on Kestrel.

[Thread pool settings](csharp/threadpool) explain most of the CPU that C# uses beyond Go, and what two runtime settings change.

[Blocked application code](csharp/DISPATCH.md) shows how socket scheduling affects progress during a handler or producer wait.

[When one reader stops](PRESSURE.md) measures CPU, RSS, queued output and the other client’s latency on seven servers.

[One slot, four waiting clients](RECOVERY.md) measures how closing a connection affects the next client under load.

[Four overlapping uploads](UPLOADS.md) compares reserved content, CPU time and process memory over repeated waves.

## Protocol fixtures

From the project root, use the builds that passed the conformance suite.
[setup.sh](setup.sh) installs the checksum-pinned Go driver toolchain locally.

```sh
bash bench/setup.sh
source env.sh
./verify.sh compat
go test bench/load.go bench/load_test.go
python bench/run.py --smoke
python bench/run.py > ../scratch/trials.csv
```

The default compiles the dialect source with rustc -O. For native measurements
first require `./verify.sh native` to pass, then set
`RATTLE_EXE=src/rattle/bazel-bin/wire` for the runner. The label
Rattle-candidate alone cannot establish compiler provenance.

[The driver](load.go) sends the next request only after fully reading the
previous response. Each lane makes a fresh connection every 1,000 requests.
It checks HTTP version, status, response bytes, Date and the close decision
on every request. Each participant must return exactly one IMF-fixdate
with a matching weekday. Allow one second before the start of the request
for a cached clock tick and no time beyond the observed response. This is
a local benchmark tolerance. The [direct suite](../tests/server/date_checks.py)
checks fresh dates with no cache allowance. Any failure invalidates the trial. Latency includes connect
on the first request, writes, response reads, parsing and validation.
The p50, p95 and p99 columns use nearest ranks in microseconds.
Throughput counts completed requests divided by elapsed wall time across
all lanes. The driver and server share a host.

[The runner](run.py) starts one service at a time, rotates the order across
five trials and exercises a three-byte health response and a 4096-byte
binary echo, each at one and four concurrent connections. Each lane warms
up for 1,000 requests before measuring 5,000. Smoke mode runs a single
trial with 200 warmup and 200 measured requests per lane per workload.

## What the smoke run establishes

[Before](before.csv) and [after](after.csv) record one paired development
experiment on four shared CPU cores during Rattle bootstrap. The only
server change was enabling TCP_NODELAY on accepted dialect sockets.
Rebuild the before variant by omitting the set_nodelay line in
[fixture_server.rs](../src/rattle/src/fixture_server.rs) in a disposable copy. Treat the other
servers as unchanged controls. Warmup is too short for stable JIT results.
A closed-loop client reduces offered traffic as latency grows and therefore
understates delays under overload.

## What would support a speed claim

Freeze a release build and publish compiler flags, runtime, hardware,
CPU placement, kernel, NIC and socket configuration. Use dedicated clients
on another host. Calibrate driver headroom. Include current tuned Kestrel,
nginx and other comparable implementations with equivalent application work,
logging, response headers, limits and connection lifetimes. Separate cold
start, steady state, TLS termination, pipelining, large streams, slow peers,
error paths and recovery. Use scheduled arrivals and measure latency from
scheduled send time. Predeclare p99 and error budgets. Count timeouts
and failed validation. Compare maximum sustained correct throughput within
those budgets, CPU per byte, peak memory and allocations. Randomize runs
and report uncertainty across independent trials. Retain a separate
correctness gate for every optimization.

## Direct listeners

[Earlier smoke run](direct-smoke.csv) includes the direct C# and Blood servers
and labels the comparison adapters separately. Run `python bench/run.py
--direct --smoke` to omit the adapters. These results use the same validation
driver during concurrent compiler bootstrap. Worker counts, response header
sizes and runtime warmup differ. They are useful for detecting gross stalls.
Do not infer a production ranking.

[Date-checked smoke run](date-smoke.csv) covers all five participants,
two routes and both lane counts. It includes 10,000 measured responses
plus warmups. The older CSV files predate this check and the dialect's
Date writer. Concurrent proof checks and compiler bootstrap shared the
machine. Differences between runs cannot isolate the cost of Date.

## Blood line scanning

The original function constructed a 512-byte table in its unoptimized
LLVM body. This observation suggested a measurement. It does not tell
us how many stores execute after optimization.

The [paired probe](line_probe.py) compiles the frozen [table](reference.blood)
beside the current range checks. Before each timed loop it compares
all 256 octets in both states. The driver checks the accumulated result
against an independent checksum. Twelve measured pairs follow a warmup
for each input. A seeded shuffle balances which implementation runs first.
The process CPU metric includes startup and the initial equivalence check.
The wall timer covers only the loop.

| Input | Median table CPU time divided by branch CPU time | Median wall time ratio |
|---|---:|---:|
| Short request head | 2.89 | 4.10 |
| 512-byte value | 4.38 | 4.47 |
| 50 short fields | 2.77 | 3.16 |

[Raw probe samples](line-process.csv) and [summary](line-process.log)
come from a shared build machine. The slowest trials differed substantially.
Use the ratios to evaluate the decision function only.

The [listener comparison](line-live-shared.csv) alternated the two builds
for eight trials. Each used one connection at a time with 200 warmup and
2,000 measured requests per workload. It verified 96,000 measured
responses. The range version won 5 of 8 health trials, 6 of 8 with
a 4,096-byte field value and 4 of 8 binary echo trials. Every workload
had trials favoring each build. Background compilation and scheduling
made this unsuitable for a server ranking. [Digests and spreads](line-live-shared.log).

```sh
source env.sh
python bench/line_probe.py
go test bench/load.go bench/load_test.go
python bench/line_live.py path/to/table-wire path/to/range-wire
```
