[One connection at a time](../README.md) / [How the pools work](../../../spec/CLIENT-POOL.md) / [#289](https://github.com/davidfowl/wirelab/issues/289)

# How do our client pools do under load?

With a connection for every caller, Rattle uses about as little CPU as hyper and Blood somewhat more. Both use less than Go. When callers have to wait for a connection, both cost more CPU than Go. Our C# pool is level with `HttpClient` throughout, and behind Go once requests run at the same time.

CPU time per small GET in µs, median of seven runs, with the lowest and highest:

| Client | 1 caller, 1 connection | 8 callers, 8 connections | 64 callers, 64 connections | 64 callers, 8 connections |
|---|---:|---:|---:|---:|
| hyper | 31 (30 to 36) | 15 (13 to 18) | 10 (10 to 12) | 17 (16 to 20) |
| Rattle | 26 (25 to 32) | 15 (14 to 17) | 12 (10 to 12) | 45 (44 to 48) |
| Blood | 34 (32 to 36) | 23 (20 to 26) | 18 (16 to 23) | 36 (34 to 44) |
| Go net/http | 97 (90 to 108) | 28 (28 to 30) | 24 (22 to 25) | 23 (22 to 28) |
| C# | 94 (80 to 106) | 46 (42 to 54) | 42 (33 to 46) | 54 (49 to 60) |
| HttpClient | 88 (75 to 98) | 45 (43 to 50) | 44 (41 to 48) | 56 (52 to 61) |

Requests per second, and the 99th percentile of latency in µs. Latency includes the wait for a connection:

| Client | 1 / 1 | 8 / 8 | 64 / 64 | 64 / 8 |
|---|---:|---:|---:|---:|
| hyper | 17,059, 106 | 107,336, 189 | 189,141, 708 | 87,734, 1,045 |
| Rattle | 20,566, 90 | 71,925, 287 | 115,908, 5,068 | 34,995, 2,711 |
| Blood | 18,299, 99 | 82,098, 286 | 112,724, 1,917 | 50,805, 1,727 |
| Go net/http | 10,185, 178 | 39,948, 1,613 | 77,576, 3,398 | 52,103, 2,325 |
| C# | 14,973, 152 | 36,722, 904 | 44,281, 4,639 | 28,859, 5,156 |
| HttpClient | 15,201, 152 | 36,374, 928 | 42,371, 4,792 | 30,402, 5,710 |

## Where are we ahead, level or behind?

- **C# and `HttpClient` are level.** Their ranges overlap at every level, on every measure above.
- **C# is behind Go** on CPU and throughput at every level with more than one caller, in all seven rounds. Its p99 is better with 8 callers and worse with 64.
- **Rattle is level with hyper on CPU** with 8 callers, and close with 64 connections. hyper still answers more requests per second in every round with more than one caller.
- **Rattle's p99 is among the highest with 64 connections**, although its median is among the lowest. We have not looked into why. 64 threads share two cores there.
- **Blood** costs less CPU than Go when nobody waits, and has the better p99 at all four levels.
- **Waiting is expensive in Rattle and Blood.** Going from 8 callers to 64 on the same 8 connections triples Rattle's CPU per request and adds half to Blood's. Go's does not rise. In both of our clients each waiting request [holds a thread](../../../spec/CLIENT-POOL.md#where-do-the-three-differ). That is our likely explanation, not one we have tested. [#320](https://github.com/davidfowl/wirelab/issues/320) follows up.

**Connections:** every pool but one opened exactly as many connections as it was allowed. hyper has no maximum, so the benchmark lets only that many requests into it at once. With 64 it still opened 74 to 117 over a run. We did not check how many were open at the same time.

**Peak memory** with 64 callers and 64 connections was 8 MiB for hyper, 9 for Rattle, 12 for Blood, 14 for Go, 48 for C# and 54 for `HttpClient`. It includes the recorded latencies.

## What does this leave out?

The origin answers at once over loopback, so few requests are really in flight. A client that spends a thread on each request looks best here. It would need far more threads against an origin that takes milliseconds to answer. All six clients had two cores. This is one small GET, with no large replies and no uploads.

Do not compare these numbers with the [one-connection page](../README.md). That run was on another day with a slower machine, and there our clients had no pool.

## How it works

[run.py](run.py) starts each client on two cores and [the origin](../origin/main.go) on two others. The callers share a counter and send the next request as soon as the last one is answered. Each client checks the status and length of every reply and records how long each request took. CPU time is read from outside, after a warmup of 20,000 requests. The origin counts the connections it accepts, warmup included.

27 December 2026, on a virtual machine with four cores and no other work, Linux 6.18. .NET SDK 11.0.101, Go 1.27.5, hyper 1.13.1 with hyper-util 0.1.22 and tokio 1.55.0, Blood 0.0.19, and the proved native build of Rattle. The library code is that of [e3d5bd62](https://github.com/davidfowl/wirelab/commit/e3d5bd62). [results.csv](results.csv) has all 168 runs of 60,000 requests. The order was shuffled in each round. The origin never used more than 1.42 of its two cores.

## Run it

From this folder, with the tools from `env.sh`:

```sh
(cd ../origin && go build -o origin main.go)
(cd go && go build -o client main.go)
(cd hyper && cargo build --release)
(cd blood && blood build -o client)
dotnet build csharp -c Release
(cd ../../../src/rattle && bazel build :client_pool_bench)
python run.py --csv results.csv
```

A full run takes about seven minutes.
