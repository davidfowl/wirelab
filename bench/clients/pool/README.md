[One connection at a time](../README.md) / [How the pools work](../../../spec/CLIENT-POOL.md) / [#289](https://github.com/davidfowl/wirelab/issues/289)

# How do our client pools do under load?

Rattle's async pool uses the least CPU once 64 callers are busy, and answers the most requests per second there. Its cost is a single caller, where the blocking pool needs less than half the CPU. C# uses less CPU than Go at 8 and 64 callers and is about level with `HttpClient`.

**Correction.** An [earlier version](https://github.com/davidfowl/wirelab/blob/24ed1c68/bench/clients/pool/README.md) of this page said C# was behind Go on CPU. It gave .NET 20,000 requests of warmup. [.NET was still compiling its hot code](#why-did-net-look-slower-before) in the measured part. Both .NET clients now get 200,000.

CPU time per small GET in µs, median of seven runs, with the lowest and highest:

| Client | 1 caller, 1 connection | 8 callers, 8 connections | 64 callers, 64 connections | 64 callers, 8 connections |
|---|---:|---:|---:|---:|
| Rattle async | 52 (50 to 55) | 16 (15 to 18) | 9 (8 to 9) | 14 (12 to 14) |
| hyper | 26 (24 to 27) | 18 (17 to 20) | 15 (14 to 16) | 21 (20 to 26) |
| Rattle | 22 (22 to 24) | 15 (14 to 16) | 15 (14 to 17) | 31 (26 to 34) |
| Blood | 28 (27 to 30) | 23 (23 to 24) | 23 (21 to 27) | 38 (34 to 42) |
| C# | 89 (79 to 101) | 24 (22 to 26) | 18 (16 to 20) | 25 (23 to 28) |
| HttpClient | 86 (80 to 99) | 23 (22 to 26) | 16 (15 to 17) | 23 (22 to 26) |
| Go net/http | 87 (77 to 90) | 32 (30 to 32) | 30 (27 to 35) | 28 (24 to 31) |

Requests per second, and the 99th percentile of latency in µs. Latency includes the wait for a connection:

| Client | 1 / 1 | 8 / 8 | 64 / 64 | 64 / 8 |
|---|---:|---:|---:|---:|
| Rattle async | 12,144, 344 | 69,193, 325 | 133,311, 964 | 88,905, 1,199 |
| hyper | 20,861, 106 | 96,826, 258 | 124,777, 1,156 | 81,212, 1,559 |
| Rattle | 22,732, 109 | 73,012, 332 | 92,539, 5,313 | 52,952, 2,640 |
| Blood | 20,755, 116 | 80,235, 357 | 84,353, 2,932 | 50,825, 2,212 |
| C# | 14,793, 322 | 64,284, 554 | 92,197, 2,864 | 59,618, 2,902 |
| HttpClient | 15,645, 240 | 62,510, 656 | 98,452, 2,707 | 62,030, 2,767 |
| Go net/http | 11,166, 280 | 41,185, 1,217 | 62,283, 4,250 | 47,211, 3,453 |

## Where are we ahead, level or behind?

- **Rattle async is ahead of hyper** on CPU in all seven rounds with 64 callers, and on requests per second in six. With 8 callers hyper answers more requests per second in every round. With one caller hyper is well ahead.
- **Rattle async or blocking?** Blocking is much cheaper with one caller, about 1 µs cheaper with 8, and behind with 64. Blocking uses a thread for each request.
- **C# is ahead of Go** on CPU, requests per second and p99 in all seven rounds at 8 and 64 callers. With one caller they are level on CPU.
- **C# and `HttpClient` are about level.** `HttpClient` used less CPU in five or six of seven rounds with 64 callers. We do less per call, so level is not good enough.
- **Blood is ahead of Go** on CPU when nobody waits, and has the better p99 in at least five of seven rounds at every level.
- **When callers wait, Blood uses more CPU than Go** in every round, and blocking Rattle in five of seven.
- **Blocking Rattle's p99 is the highest with 64 connections**, although its median is the lowest. We have not looked into why. 64 threads share two cores there.

## What if the origin is slow?

Here the origin waits 100 ms before each reply, and 1,000 callers may open 1,000 connections. No client can pass 10,000 requests per second. Medians of five runs:

| Client | Threads | CPU per request, µs | Peak MiB | Requests per second | p99, ms |
|---|---:|---:|---:|---:|---:|
| Rattle async | 2 | 15 (12 to 16) | 3.8 | 9,769 | 110 |
| hyper | 3 | 26 (24 to 28) | 25 | 9,781 | 105 |
| Go net/http | 6 | 50 (48 to 54) | 54 | 9,630 | 117 |
| C# | 15 | 28 (26 to 34) | 157 | 9,737 | 108 |
| HttpClient | 17 | 27 (26 to 28) | 131 | 9,690 | 111 |
| Rattle | 1,001 | 36 (35 to 44) | 69 | 9,550 | 110 |
| Blood | 255 | 44 (42 to 49) | 35 | 2,470 | 104 |

Blocking Rattle keeps up because this machine can hold 1,000 threads. Blood's runtime ran about 254 callers at a time, so the others had not started. Its p99 leaves out the time they waited to start. [#321](https://github.com/davidfowl/wirelab/issues/321) is about giving Blood a pool that needs no thread for a waiting request. The .NET clients got more warmup than the rest, and peak memory includes it. All rows are in [slow.csv](slow.csv).

## What does a waiting request cost?

In the blocking Rattle pool and in Blood each waiting request [holds a thread](../../../spec/CLIENT-POOL.md#where-do-they-differ), and a free connection goes to the one that has waited longest. So a request sleeps twice, once for its turn and once for its reply.

The first version of both pools slept more than that. It woke the next request while it still held the pool's lock, so that request often woke only to sleep again on the lock. Now the lock is free first ([#320](https://github.com/davidfowl/wirelab/issues/320)). [switches.py](switches.py) compares the builds in a separate run, with 64 callers on 8 connections and seven rounds:

| Build | Sleeps per request | CPU per request, µs | Requests per second | p99, µs |
|---|---:|---:|---:|---:|
| Rattle before | 2.77 | 49.1 (44.8 to 53.5) | 31,191 | 3,127 |
| Rattle | 1.97 | 30.0 (27.3 to 32.4) | 52,569 | 1,767 |
| Blood before | 2.42 | 39.0 (37.3 to 42.4) | 46,648 | 2,101 |
| Blood | 1.93 | 32.0 (30.7 to 33.3) | 60,253 | 1,605 |
| Go net/http | 0.07 | 24.9 (23.5 to 25.4) | 49,436 | 2,726 |
| hyper | 0.20 | 18.4 (17.3 to 19.1) | 84,637 | 1,079 |

With 8 callers on 8 connections the builds before and after overlap. Go and hyper switch between requests without putting a thread to sleep. Rattle's async pool now does the same and still serves the first to wait first. It is not in this older run. All rows are in [switches.csv](switches.csv).

**Connections:** every pool but one opened exactly as many connections as it was allowed. hyper has no maximum, so the benchmark lets only that many requests into it at once. With 64 it still opened 76 to 118 over a run. We did not check how many were open at the same time.

**Peak memory** with 64 callers and 64 connections was 5 MiB for Rattle async, 8 for hyper, 9 for Rattle, 12 for Blood, 14 for Go, 62 for `HttpClient` and 63 for C#. It includes the recorded latencies.

## Why did .NET look slower before?

.NET first compiles a method quickly and later compiles the hot ones again. We varied only the warmup, with 8 callers on 8 connections. User plus kernel CPU for C#, in µs per request:

| Requests before measuring | C# | C# with inline completions |
|---:|---:|---:|
| 20,000 | 33.2 + 13.5 | 24.7 + 9.7 |
| 60,000 | 12.2 + 10.7 | 11.2 + 7.2 |
| 150,000 | 11.3 + 10.7 | 5.8 + 6.8 |
| 1,000,000 | 12.2 + 10.0 | 6.3 + 7.5 |

So a .NET program that makes a few thousand requests and exits really does pay the higher price. One that keeps running does not. Other builds ran on the machine during these trials, so read them for the trend.

With inline completions, .NET runs our code on the thread that saw the socket become ready. That is only safe if [nothing blocks that thread](../../csharp/threadpool). We also tried our library on an epoll loop of our own instead of .NET's sockets. With two threads the two overlapped, so we did not pursue it ([#271](https://github.com/davidfowl/wirelab/issues/271)).

## What does this leave out?

All clients had two cores. This is one small GET, with no large replies and no uploads. In the first set of runs the origin answers at once over loopback, so few requests are really in flight. A client that spends a thread on each request looks best there.

Do not compare these numbers with the [one-connection page](../README.md). That run was on another day with a slower machine, and there our clients had no pool.

## How it works

[run.py](run.py) starts each client on two cores and [the origin](../origin/main.go) on two others. The callers share a counter and send the next request as soon as the last one is answered. Each client checks the status and length of every reply and records how long each request took. CPU time is read from outside, after a warmup of 20,000 requests, or 200,000 for the .NET clients. The origin counts the connections it accepts, warmup included.

27 December 2026, on a virtual machine with four cores and no other work, Linux 6.18. .NET SDK 11.0.101, Go 1.27.5, hyper 1.13.1 with hyper-util 0.1.22 and tokio 1.55.0, Blood 0.0.19, and the proved native build of Rattle. The library code is that of [edf507cb](https://github.com/davidfowl/wirelab/commit/edf507cb). The table of sleeps used [1a16aed4](https://github.com/davidfowl/wirelab/commit/1a16aed4), and its builds before the change are from [e3d5bd62](https://github.com/davidfowl/wirelab/commit/e3d5bd62). [results.csv](results.csv) has all 196 runs of 60,000 requests, and [slow.csv](slow.csv) 35 of 20,000. The order was shuffled in each round. The origin never used more than 1.27 of its two cores.

## Run it

From this folder, with the tools from `env.sh`:

```sh
(cd ../origin && go build -o origin main.go)
(cd go && go build -o client main.go)
(cd hyper && cargo build --release)
(cd blood && blood build -o client)
dotnet build csharp -c Release
(cd ../../../src/rattle && bazel build :client_pool_bench :async_pool_bench)
python run.py --csv results.csv
python run.py --delay 100 --rounds 5 --csv slow.csv
python switches.py --csv switches.csv NAME=COMMAND ...
```

The first run takes about twelve minutes and the second about three. The second needs a limit of more than 1,024 open files.
