[One connection at a time](../README.md) / [How the pools work](../../../spec/CLIENT-POOL.md) / [#289](https://github.com/davidfowl/wirelab/issues/289)

# How do our client pools do under load?

With a connection for every caller, Rattle uses about as little CPU as hyper and Blood somewhat more. Both use less than Go. When callers have to wait for a connection, both use somewhat more CPU than Go, but answer more requests per second with a better p99. Our C# pool is about level with `HttpClient`, and behind Go on CPU once requests run at the same time.

CPU time per small GET in µs, median of seven runs, with the lowest and highest:

| Client | 1 caller, 1 connection | 8 callers, 8 connections | 64 callers, 64 connections | 64 callers, 8 connections |
|---|---:|---:|---:|---:|
| hyper | 33 (31 to 34) | 14 (14 to 18) | 11 (10 to 12) | 18 (18 to 20) |
| Rattle | 28 (27 to 31) | 16 (16 to 18) | 12 (11 to 14) | 30 (27 to 31) |
| Blood | 36 (34 to 39) | 23 (22 to 25) | 19 (18 to 26) | 34 (31 to 38) |
| Go net/http | 104 (99 to 108) | 32 (30 to 35) | 26 (24 to 32) | 25 (25 to 27) |
| C# | 101 (85 to 103) | 50 (46 to 56) | 43 (41 to 50) | 60 (52 to 65) |
| HttpClient | 97 (83 to 106) | 50 (48 to 58) | 48 (45 to 51) | 56 (51 to 60) |

Requests per second, and the 99th percentile of latency in µs. Latency includes the wait for a connection:

| Client | 1 / 1 | 8 / 8 | 64 / 64 | 64 / 8 |
|---|---:|---:|---:|---:|
| hyper | 15,958, 111 | 109,161, 185 | 168,326, 888 | 85,775, 1,063 |
| Rattle | 18,038, 105 | 72,281, 312 | 112,694, 4,972 | 52,398, 1,681 |
| Blood | 16,758, 109 | 76,703, 313 | 104,304, 2,110 | 56,642, 1,616 |
| Go net/http | 9,542, 200 | 36,961, 1,762 | 73,898, 3,302 | 47,551, 2,839 |
| C# | 14,077, 162 | 34,545, 860 | 44,283, 4,563 | 26,223, 5,988 |
| HttpClient | 14,092, 163 | 32,920, 1,068 | 38,585, 5,465 | 29,591, 5,284 |

## Where are we ahead, level or behind?

- **C# and `HttpClient` are about level.** Neither is ahead at every level. C# answered more requests per second in all seven rounds with 64 connections, and `HttpClient` in all seven when callers waited. An [earlier run](https://github.com/davidfowl/wirelab/blob/14e387b5/bench/clients/pool/README.md) showed neither difference that clearly.
- **C# is behind Go** on CPU at every level with more than one caller, in all seven rounds. Its p99 is better with 8 callers and worse with 64.
- **Rattle is close to hyper on CPU** when nobody waits. hyper still answers more requests per second in every round with more than one caller.
- **Rattle's p99 is among the highest with 64 connections**, although its median is among the lowest. We have not looked into why. 64 threads share two cores there.
- **Blood** costs less CPU than Go when nobody waits, and has the better p99 at all four levels.
- **When callers wait, Rattle and Blood use more CPU than Go** in every round. They also answer more requests per second and have a better p99 in every round.

## What does a waiting request cost?

In Rattle and Blood each waiting request [holds a thread](../../../spec/CLIENT-POOL.md#where-do-the-three-differ), and a free connection goes to the one that has waited longest. So a request sleeps twice, once for its turn and once for its reply.

The first version of both pools slept more than that. It woke the next request while it still held the pool's lock, so that request often woke only to sleep again on the lock. Now the lock is free first ([#320](https://github.com/davidfowl/wirelab/issues/320)). [switches.py](switches.py) compares the builds, with 64 callers on 8 connections and seven rounds:

| Build | Sleeps per request | CPU per request, µs | Requests per second | p99, µs |
|---|---:|---:|---:|---:|
| Rattle before | 2.77 | 49.1 (44.8 to 53.5) | 31,191 | 3,127 |
| Rattle | 1.97 | 30.0 (27.3 to 32.4) | 52,569 | 1,767 |
| Blood before | 2.42 | 39.0 (37.3 to 42.4) | 46,648 | 2,101 |
| Blood | 1.93 | 32.0 (30.7 to 33.3) | 60,253 | 1,605 |
| Go net/http | 0.07 | 24.9 (23.5 to 25.4) | 49,436 | 2,726 |
| hyper | 0.20 | 18.4 (17.3 to 19.1) | 84,637 | 1,079 |

With 8 callers on 8 connections the builds before and after overlap. Go and hyper switch between requests without putting a thread to sleep. To get much closer to them, our pools would have to stop holding a thread for each waiting request, or stop serving the first to wait first. All rows are in [switches.csv](switches.csv).

**Connections:** every pool but one opened exactly as many connections as it was allowed. hyper has no maximum, so the benchmark lets only that many requests into it at once. With 64 it still opened 77 to 116 over a run. We did not check how many were open at the same time.

**Peak memory** with 64 callers and 64 connections was 8 MiB for hyper, 9 for Rattle, 12 for Blood, 14 for Go, 47 for C# and 54 for `HttpClient`. It includes the recorded latencies.

## What does this leave out?

The origin answers at once over loopback, so few requests are really in flight. A client that spends a thread on each request looks best here. It would need far more threads against an origin that takes milliseconds to answer. All six clients had two cores. This is one small GET, with no large replies and no uploads.

Do not compare these numbers with the [one-connection page](../README.md). That run was on another day with a slower machine, and there our clients had no pool.

## How it works

[run.py](run.py) starts each client on two cores and [the origin](../origin/main.go) on two others. The callers share a counter and send the next request as soon as the last one is answered. Each client checks the status and length of every reply and records how long each request took. CPU time is read from outside, after a warmup of 20,000 requests. The origin counts the connections it accepts, warmup included.

27 December 2026, on a virtual machine with four cores and no other work, Linux 6.18. .NET SDK 11.0.101, Go 1.27.5, hyper 1.13.1 with hyper-util 0.1.22 and tokio 1.55.0, Blood 0.0.19, and the proved native build of Rattle. The library code is that of [1a16aed4](https://github.com/davidfowl/wirelab/commit/1a16aed4). The builds before the change are from [e3d5bd62](https://github.com/davidfowl/wirelab/commit/e3d5bd62). [results.csv](results.csv) has all 168 runs of 60,000 requests. The order was shuffled in each round. The origin never used more than 1.42 of its two cores.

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
python switches.py --csv switches.csv NAME=COMMAND ...
```

A full run takes about seven minutes.
