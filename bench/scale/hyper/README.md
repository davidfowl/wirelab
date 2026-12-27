[Scale comparisons](../README.md#replay-the-scale-comparisons)

# A second event-driven comparison

How much CPU does a small GET cost when the server can share the
stored bytes? This loopback application runs Hyper 1.13.1 with HTTP/1
enabled, using the same version as the [client](../../clients/hyper/).
It is a benchmark peer. WireLab's servers do not link it.

The [handler](src/main.rs) collects each PUT up to 16 MiB before
taking the write lock. The first PUT creates a value (201), later PUTs
replace it (204). GET takes a shared reference to an immutable value
under the read lock and releases the lock before sending. A replacement
can leave an older value alive while its readers finish. The upload cap
applies per body. There is no aggregate memory or connection bound here.

The [driver](../requests/) alternates each upload with an exact GET on
the same connection. It also measures 50 fields and a new connection
through EOF. The [active](../active/) and [idle](../idle/) drivers use a
three-byte value. These are application comparisons. For example, nginx
serves a file, while Hyper keeps the value in memory.

## What changed when we added Hyper?

**The lowest CPU per GET and the smallest process belonged to different
servers.** At 1,000 active clients Hyper used 9.39 µs per GET. Native
Rattle used 11.33 µs but its sampled peak was 1.92 MiB against Hyper's
15.42 MiB. After a pause on 10,000 clients, Blood used the least CPU
per GET (10.97 µs). The number of connections and their activity both
matter.

Five-round medians from one Linux loopback run. The first four columns
measure 20 waves of 1,000 clients each. The last two measure a **separate**
trial with 10,000 clients, two quiet seconds and one GET per connection.
PSS counts process memory including a proportional share of shared pages.
It excludes kernel socket memory and tells us neither allocation rates nor
the size of the live managed heap.

| Store | GET/s | CPU µs/GET | p99 ms | Sampled peak MiB | Paused MiB | First p99 ms |
|---|---:|---:|---:|---:|---:|---:|
| nginx | 58,813 | 16.32 | 19.30 | 3.30 | 10.97 | 201.49 |
| nginx ×4 | 102,220 | 13.40 | 14.22 | 8.79 | 25.86 | 129.77 |
| nginx ×4 repeat | 104,328 | 13.96 | 13.72 | 8.77 | 25.88 | 136.95 |
| Go | 77,171 | 25.90 | 20.65 | 40.54 | 197.68 | 186.33 |
| Node | 26,705 | 46.08 | 70.96 | 83.58 | 177.52 | 469.92 |
| Kestrel | 44,055 | 49.54 | 48.59 | 93.27 | 181.13 | 622.77 |
| C# | 82,362 | 18.67 | 22.37 | 48.66 | 77.28 | 149.11 |
| Blood | 91,172 | 10.74 | 13.02 | 2.73 | 5.73 | 108.11 |
| Native Rattle | 89,418 | 11.33 | 15.52 | 1.92 | 3.83 | 150.18 |
| Hyper | 142,065 | 9.39 | 9.92 | 15.42 | 102.86 | 117.81 |

**What moved between repeats?** At 1,000 clients, the same four-worker
nginx build gave 0.72–1.11× the throughput, 0.96–1.25× the CPU and
0.61–3.86× the p99 of its paired launch. Reported p99 starts at wave
release and includes client scheduling. At 10,000 clients C# took
110.40 ms at p99 to start sending and 108.29 ms at p99 from starting
to finishing. Those ranks can belong to different clients. Adding them
cannot reconstruct the observed 149.11 ms. The [active records](results/active/)
also show that releasing 1,000 clients together did not guarantee 1,000
simultaneous requests at the server.

**Quiet CPU depends on when we start the clock.** In the separate
[settling check](results/idle/settle.jsonl) with 100 connections, median
C# CPU fell from 1.377 ms/s to a recorded zero across three consecutive
two-second windows. Kestrel fell from 15.015 to 1.023. In all five
rounds both fell. A zero means no CPU increment was observed. The
10,000-client experiment measured only the first window, which includes
work that continues after warmup. It cannot estimate steady idle CPU.

### Where should we spend the next CPU budget?

The [single-client request trials](results/requests/trials.jsonl.gz)
checked 12,000 GETs including 4,000 new connections through EOF, plus
4,500 PUTs followed by 4,500 exact GETs on the same sockets. One
important gap survives changing the benchmark from persistent connections
to churn. C# spent more CPU than single-process nginx in every churn
round. Hyper's advantage on small reused GETs also disappeared on churn.

| CPU µs per response | Small GET | 50 fields | New TCP | Fixed 16 MiB | Chunked 16 MiB |
|---|---:|---:|---:|---:|---:|
| nginx | 23.74 | 20.36 | 42.57 | 11,551 | 11,526 |
| C# | 28.81 | 54.53 | 300.56 | 21,171 | 17,689 |
| Blood | 20.15 | 21.13 | 60.04 | 14,172 | 12,561 |
| Native Rattle | 14.93 | 25.21 | 47.72 | 15,370 | 18,173 |
| Hyper | 10.99 | 14.89 | 82.72 | 22,001 | 24,381 |

Each large operation includes the PUT and GET, so CPU is divided by
two responses. Latency covers the complete pair. With just three
16 MiB pairs per trial its p99 is the slowest pair. A 16 MiB chunked
pair took a median 23.30 ms for Blood and 47.11 ms for Rattle.
The store and its allocation strategy can change these numbers.
Profile accept, dispatch and teardown separately before attributing
the C# churn gap to any one stage.

All 710 trials completed. The [records](results/) contain 1,791,000
checked HTTP responses, excluding warmups, seed PUTs and recovery probes.
From the repository root run the following commands without starting servers.

```sh
python -m bench.scale.matrix --replay bench/scale/hyper/results
python -m bench.scale.hyper.gaps
python -m unittest bench.scale.test_matrix bench.scale.hyper.test_gaps
```

## Follow a gap to GitHub

`python -m bench.scale.hyper.gaps` prints CSV for every WireLab server
and metric. Replay the complete matrix first. Each comparison uses
the median of five per-trial measurements. The best median can
come from any server, including the repeat. The last two columns show
how often the same peer did better in paired rounds and which issue
tracks a gap of at least 10% of that peer's median. If the best counter
is zero, any positive value is flagged. This is the triage convention from
[#292](https://github.com/davidfowl/wirelab/issues/292). A flag alone
cannot distinguish a regression from jitter. No comparison is issued
for a workload with a failed trial.

Of 336 comparisons, 273 crossed that threshold. C# had 112 flags,
Blood 98 and Rattle 63. These metrics overlap. For example, one
long pause can affect both throughput and p99. In 226 flagged
comparisons the same peer led in all five rounds. Repeat those
comparisons first on separate machines.

| Evidence to collect next | Tracker |
|---|---|
| Separate client delay from throughput and p50/p99 under sustained arrivals. Repeat switch counts with longer pauses. | [#9](https://github.com/davidfowl/wirelab/issues/9) |
| Trace CPU for small GET, large head, connection churn and PUT plus GET separately. | [C# #295](https://github.com/davidfowl/wirelab/issues/295), [Blood and Rattle #297](https://github.com/davidfowl/wirelab/issues/297) |
| Account for process memory before, during and after a burst, including live connections. | [C# #296](https://github.com/davidfowl/wirelab/issues/296), [aggregate bounds #4](https://github.com/davidfowl/wirelab/issues/4) |

Two related workloads use different admission rules. Keep their figures
separate from the spare-capacity measurements above.

- [Full listener #293](../../../tests/server/admission/handover/comparison/)
  checked 268,790 replies. With 16 clients and eight slots all three
  WireLab servers answered everyone. nginx served initial requests sooner
  but 57/74 reuses got no bytes. Rattle missed two reuses at nine clients.
  At defaults, Blood later answered all 256 clients in each of three runs
  after the worker change. [#303](https://github.com/davidfowl/wirelab/issues/303)
  tracks the admission and reuse tradeoff.
- [Slow readers #291](../../../tests/server/slow_replies/) still produced
  one-second misses with eight workers. The matched slow-client comparison
  is outstanding. The ordinary GET results cannot fill that row.

## Reproduce

Follow the [build and capture commands](../README.md#replay-the-scale-comparisons).
Run the release binary directly as `hyper-store PORT` for a single listener.
The matrix launches a new process on an ephemeral loopback port for each
trial. For a single suite, give the runner `--hyper PATH` and its report
`--with-hyper`. The matrix supplies both automatically.

Five rounds cover 100 active trials, 150 idle trials and 450 request
trials. Each schedule includes two launches of the same four-worker nginx
build. The ten extra .NET settling trials still compare only C# and
Kestrel. Replay checks the schedule independently of the server names in
the input, so removing a server cannot turn a new run into a legacy run.

### Builds and limits

[Binary and script hashes](artifacts.sha256) identify the measured
stores. The harness at a5e873a6 used the applications at 7780e93a.
The host ran Linux 6.18.64 x86-64 with a four-CPU quota. We pinned
client and server to CPUs 0–3 together, set GOMAXPROCS,
DOTNET_PROCESSOR_COUNT and TOKIO_WORKER_THREADS to 4 and used an
isolated loopback namespace. Other jobs shared the quota, including a
native build on CPU 4. Recovery windows can overlap each other.
Shared runtime pages are apportioned across processes, so an idle
PSS reading in the 100-connection batch can differ from an isolated
run of the same program.

- Python 3.12.14, Go 1.27.5, Node 24.22.3 and nginx 1.31.12.
- .NET SDK 11.0.101 and runtime 11.0.1. Both C# and Kestrel used
  Release builds, JIT and server GC. This matrix did not run Native AOT.
- Blood 0.0.19 and native Rattle 3237c149 used eight workers.
  The source-matched binaries were reused. Rattle's store matched
  its compiler verdict byte for byte. Cached dependencies remain
  outside a clean bootstrap claim.
- Rust 1.100.1 built [Hyper 1.13.1 and Tokio 1.55.0](Cargo.lock)
  in release mode with the lock file. Only the comparison peer used Cargo.

The Lean checks cover [overlap](../active/Overlap.lean),
[quiet windows](../idle/Window.lean) and [freshness](../requests/Fresh.lean)
under their stated assumptions. They do not verify process clocks, the
network, the runtime scheduler or the relative speed of the servers.
