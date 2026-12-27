[One connection at a time](../README.md) / [How the pools work](../../../spec/CLIENT-POOL.md) / [#289](https://github.com/davidfowl/wirelab/issues/289)

# How do our client pools do under load?

Blood's async pool uses the least CPU from 8 callers up, about half of hyper's with 64. Rattle's async pool is second with 64 callers, but one caller costs it twice as much as the blocking pool. C# uses less CPU than Go at 8 and 64 callers and is about level with `HttpClient`.

**The Blood number is not quite like the others.** Its results arrive in a callback on the pool's own loop, and that callback starts the next request. Every other client hands the result to a separate caller. If you pass Blood's results on to other tasks, expect a cost closer to Rattle's async pool.

**Correction.** An [earlier version](https://github.com/davidfowl/wirelab/blob/24ed1c68/bench/clients/pool/README.md) of this page said C# was behind Go on CPU. It gave .NET 20,000 requests of warmup. [.NET was still compiling its hot code](#why-did-net-look-slower-before) in the measured part. Both .NET clients now get 200,000.

CPU time per small GET in µs, median of seven runs, with the lowest and highest:

| Client | 1 caller, 1 connection | 8 callers, 8 connections | 64 callers, 64 connections | 64 callers, 8 connections |
|---|---:|---:|---:|---:|
| Blood async | 24 (22 to 27) | 8 (7 to 12) | 7 (6 to 8) | 9 (7 to 10) |
| Rattle async | 53 (48 to 55) | 17 (16 to 18) | 9 (8 to 10) | 13 (12 to 14) |
| hyper | 26 (24 to 29) | 18 (17 to 19) | 16 (14 to 18) | 20 (19 to 23) |
| Rattle | 22 (21 to 24) | 15 (14 to 17) | 15 (14 to 16) | 30 (27 to 35) |
| Blood | 28 (27 to 32) | 23 (21 to 26) | 23 (19 to 24) | 38 (35 to 44) |
| C# | 90 (77 to 99) | 25 (21 to 27) | 19 (16 to 20) | 25 (24 to 27) |
| HttpClient | 84 (76 to 98) | 24 (21 to 27) | 17 (15 to 17) | 24 (23 to 28) |
| Go net/http | 80 (75 to 99) | 30 (29 to 33) | 30 (26 to 34) | 28 (24 to 31) |

Requests per second, and the 99th percentile of latency in µs. Latency includes the wait for a connection:

| Client | 1 / 1 | 8 / 8 | 64 / 64 | 64 / 8 |
|---|---:|---:|---:|---:|
| Blood async | 22,903, 93 | 114,632, 211 | 137,131, 1,134 | 107,915, 1,076 |
| Rattle async | 12,382, 301 | 63,709, 372 | 125,837, 1,157 | 90,595, 1,378 |
| hyper | 20,207, 104 | 98,256, 210 | 117,019, 1,281 | 87,085, 1,348 |
| Rattle | 24,447, 83 | 71,597, 318 | 94,430, 5,186 | 53,379, 2,608 |
| Blood | 21,519, 102 | 74,609, 344 | 84,650, 2,852 | 49,119, 2,489 |
| C# | 14,004, 345 | 56,467, 702 | 89,670, 2,954 | 57,760, 2,634 |
| HttpClient | 14,979, 268 | 60,410, 711 | 93,023, 3,355 | 58,734, 2,985 |
| Go net/http | 12,187, 249 | 41,922, 1,164 | 60,421, 4,388 | 45,139, 3,302 |

## Where are we ahead, level or behind?

- **Blood async is ahead of hyper** on CPU in all seven rounds with 8 or 64 callers and in six with one. It answered more requests per second in at least six rounds at every level. p99 is about level.
- **Rattle async is ahead of hyper** on CPU in all seven rounds with 64 callers, and on requests per second in at least six. With 8 callers hyper answers more requests per second in every round. With one caller hyper is well ahead.
- **Rattle async or blocking?** Blocking is much cheaper with one caller, about 2 µs cheaper with 8, and behind with 64. Blocking uses a thread for each request.
- **C# is ahead of Go** on CPU, requests per second and p99 in at least six of seven rounds at 8 and 64 callers. With one caller Go used less CPU in six rounds, and C# answered more requests per second in all.
- **C# and `HttpClient` are about level**, but `HttpClient` used about 2 µs less in every round with 64 connections. We do less per call, so level is not good enough.
- **Blocking Blood is ahead of Go** on CPU when nobody waits, and has the better p99 in at least six of seven rounds at every level.
- **When callers wait, blocking Blood uses more CPU than Go** in every round, and blocking Rattle in six.
- **Blocking Rattle's p99 is the highest with 64 connections**, although its median is the lowest. We have not looked into why. 64 threads share two cores there.

## What if the origin is slow?

Here the origin waits 100 ms before each reply, and 1,000 callers may open 1,000 connections. No client can pass 10,000 requests per second. Medians of five runs:

| Client | Threads | CPU per request, µs | Peak MiB | Requests per second | p99, ms |
|---|---:|---:|---:|---:|---:|
| Blood async | 3 | 12 (12 to 14) | 4.0 | 9,770 | 110 |
| Rattle async | 2 | 15 (15 to 16) | 3.8 | 9,767 | 111 |
| hyper | 3 | 26 (25 to 29) | 25 | 9,772 | 106 |
| Rattle | 1,001 | 38 (36 to 46) | 69 | 9,568 | 116 |
| Blood | 255 | 44 (42 to 48) | 34 | 2,469 | 104 |
| C# | 16 | 28 (27 to 31) | 159 | 9,695 | 108 |
| HttpClient | 17 | 25 (24 to 28) | 131 | 9,634 | 114 |
| Go net/http | 6 | 50 (47 to 60) | 55 | 9,573 | 117 |

Blocking Rattle keeps up because this machine can hold 1,000 threads. Blood's runtime ran about 254 blocking callers at a time, so the others had not started, and their wait is missing from the p99. Blood's async pool has neither problem ([#321](https://github.com/davidfowl/wirelab/issues/321)). The .NET clients got more warmup than the rest, and peak memory includes it. All rows are in [slow.csv](slow.csv).

**The C# row is from before the next change.**

## What does a waiting request hold in C#?

Almost nothing now ([#331](https://github.com/davidfowl/wirelab/issues/331)). It used to hold two 8 KiB buffers it had no use for. Median of five runs with the same 1,000 callers and 100 ms, and the lowest and highest:

| Client | Peak MiB | CPU per request, µs |
|---|---:|---:|
| C# before | 150 (148 to 150) | 23.5 (23 to 26) |
| **C# now** | **90** (90 to 90) | **19.5** (18 to 22) |
| HttpClient | 112 (111 to 118) | 20.0 (20 to 22) |
| C# now, 1 MiB gen0 | 61 (61 to 62) | 20.0 (19 to 20) |
| Go net/http | 54 (53 to 55) | 38.5 (38 to 40) |
| C# before, Native AOT, 1 MiB gen0 | 60 (59 to 63) | 28.0 (28 to 30) |
| **C# now, Native AOT, 1 MiB gen0** | **25** (25 to 26) | **18.5** (18 to 19) |
| HttpClient, Native AOT, 1 MiB gen0 | 36 (36 to 39) | 20.0 (18 to 24) |

With Native AOT and a small first generation our client takes less than half of Go's memory. Native AOT alone is not enough: with the default generation it peaks at 79. On the JIT runtime we are above Go. An empty program already takes 31 MiB there, and .NET keeps far more heap than the 4 MiB that are in use.

What changed:

- **No buffers while waiting.** The request's buffer goes back once it is sent. [The read buffer](../../../src/csharp/LateBuffer.cs) goes back while the read waits, and comes again with the reply. That needs no extra system call.
- **One timer per connection.** Each request made a new one.
- **The wait is near the top.** In .NET every nested call that waits keeps an object.

| | Before | Now |
|---|---:|---:|
| In use with 1,000 waiting, MiB | 19.5 | 3.7 |
| Allocated per request, bytes | 3,277 | 1,842 |

`HttpClient` had 11.2 and 1,995. These come from one run each of a changed benchmark.

CPU per small GET in µs without a delay. "Copy" is the old build again:

| Callers | Before | Copy | Now | HttpClient |
|---|---:|---:|---:|---:|
| 1 | 68.0 | 65.3 | 67.7 | 70.3 |
| 8 | 21.2 | 20.8 | 21.2 | 21.2 |
| 64 | 15.3 | 15.5 | **13.8** | 13.7 |
| 64, Native AOT | 15.8 | 15.7 | **13.8** | 14.1 |

With 64 callers the new build was lower in 7 of 7 rounds. With 1 and 8 there is no clear change. [waiting.csv](waiting.csv) has all rows. [A test](../../../tests/library/csharp/WaitingClientChecks.cs) checks that waiting requests hold no buffer, that what goes back is cleared, and that a reused timer cannot end a later request.

Settings: `dotnet publish -c Release -r linux-x64 -p:PublishAot=true -p:ServerGarbageCollection=false -p:InvariantGlobalization=true` and `DOTNET_GCgen0size=0x100000`. The JIT row with a 1 MiB gen0 also has `DOTNET_gcServer=0`. JIT clients got 60,000 requests of warmup here, 200,000 with 8 and 64 callers and 150,000 with one. The others got 20,000 to 40,000.

## What does a waiting request cost?

In the blocking Rattle and Blood pools each waiting request [holds a thread](../../../spec/CLIENT-POOL.md#where-do-they-differ), and a free connection goes to the one that has waited longest. So a request sleeps twice, once for its turn and once for its reply.

The first version of both pools slept more than that. It woke the next request while it still held the pool's lock, so that request often woke only to sleep again on the lock. Now the lock is free first ([#320](https://github.com/davidfowl/wirelab/issues/320)). [switches.py](switches.py) compares the builds in a separate run, with 64 callers on 8 connections and seven rounds:

| Build | Sleeps per request | CPU per request, µs | Requests per second | p99, µs |
|---|---:|---:|---:|---:|
| Rattle before | 2.77 | 49.1 (44.8 to 53.5) | 31,191 | 3,127 |
| Rattle | 1.97 | 30.0 (27.3 to 32.4) | 52,569 | 1,767 |
| Blood before | 2.42 | 39.0 (37.3 to 42.4) | 46,648 | 2,101 |
| Blood | 1.93 | 32.0 (30.7 to 33.3) | 60,253 | 1,605 |
| Go net/http | 0.07 | 24.9 (23.5 to 25.4) | 49,436 | 2,726 |
| hyper | 0.20 | 18.4 (17.3 to 19.1) | 84,637 | 1,079 |

With 8 callers on 8 connections the builds before and after overlap. Go and hyper switch between requests without putting a thread to sleep. Our async pools now do the same and still serve the first to wait first. They are not in this older run. All rows are in [switches.csv](switches.csv).

**Connections:** every pool but one opened exactly as many connections as it was allowed. hyper has no maximum, so the benchmark lets only that many requests into it at once. With 64 it still opened 106 to 118 over a run, and a few extra at some of the 8-connection levels. We did not check how many were open at the same time.

**Peak memory** with 64 callers and 64 connections was 3 MiB for Blood async, 4 for Rattle async, 8 for hyper, 9 for Rattle, 12 for Blood, 14 for Go and 62 for both .NET clients. It includes the recorded latencies.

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

27 December 2026, on a virtual machine with four cores and no other work, Linux 6.18. .NET SDK 11.0.101, Go 1.27.5, hyper 1.13.1 with hyper-util 0.1.22 and tokio 1.55.0, Blood 0.0.19, and the proved native build of Rattle. The library code is that of [60bcb10e](https://github.com/davidfowl/wirelab/commit/60bcb10e). The table of sleeps used [1a16aed4](https://github.com/davidfowl/wirelab/commit/1a16aed4), and its builds before the change are from [e3d5bd62](https://github.com/davidfowl/wirelab/commit/e3d5bd62). [results.csv](results.csv) has all 224 runs of 60,000 requests, and [slow.csv](slow.csv) 40 of 20,000. The order was shuffled in each round. The origin never used more than 1.28 of its two cores.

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

The first run takes about 14 minutes and the second about four. The second needs a limit of more than 1,024 open files.
