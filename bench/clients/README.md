# How fast are our clients next to others?

On small requests Rattle and Blood cost about the same CPU as hyper, and less than a third of what Go's client uses. Our C# client costs about as much as `HttpClient`, although it does less. It is behind on a small POST.

CPU time per request in µs, median of five runs, with the lowest and highest:

| Client | small | trailer | post | large | Small GETs per second | Peak MiB, small |
|---|---:|---:|---:|---:|---:|---:|
| Rattle | 18 (16 to 21) | 18 (18 to 22) | 19 (18 to 21) | 30 (27 to 31) | 27,350 | 0.6 |
| hyper | 19 (17 to 23) | 21 (20 to 22) | 19 (18 to 20) | 24 (20 to 26) | 24,916 | 2.6 |
| Blood | 20 (18 to 22) | 20 (20 to 22) | 21 (20 to 27) | 27 (24 to 32) | 25,605 | 1.9 |
| Go net/http | 71 (63 to 73) | 74 (68 to 76) | 73 (62 to 80) | 123 (118 to 124) | 13,559 | 13.1 |
| C# | 92 (85 to 96) | 87 (72 to 92) | 94 (90 to 96) | 120 (114 to 125) | 16,682 | 160.3 |
| HttpClient | 94 (78 to 100) | 98 (84 to 101) | 85 (80 to 89) | 141 (134 to 142) | 16,734 | 157.3 |

**Read this first.** This is one connection with one request at a time on loopback. Our Blood and Rattle clients block a thread in the read. The others wait through an event loop, which costs extra here and pays off with many connections. We have not measured many connections.

- **64 KiB replies:** hyper is ahead of Rattle. Its range overlaps Blood's.
- **Go** used more CPU than Rattle, Blood and hyper in every case. On 64 KiB it is level with C#.
- **C# and `HttpClient`** are level on the small GET and the trailer. C# is ahead on 64 KiB and behind on the POST.

## Where does the time go in .NET?

A large part is handing each reply from one thread to another. With `DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS=1` both clients got cheaper:

| Client | small | trailer | post | large |
|---|---:|---:|---:|---:|
| C# | 51 (44 to 54) | 57 (54 to 64) | 53 (48 to 56) | 102 (88 to 117) |
| HttpClient | 45 (40 to 47) | 60 (58 to 65) | 47 (37 to 50) | 48 (47 to 85) |

That setting is only safe if [no callback ever blocks its thread](../csharp/threadpool). It also shows a gap of ours that the hand-off had hidden: on 64 KiB replies C# now costs more than `HttpClient`. The ranges do not overlap. In a shorter run before this one they were nearly level, so the size of the gap is uncertain. [#271](https://github.com/davidfowl/wirelab/issues/271) follows up.

## What was measured?

26 December 2026, on a virtual machine with four 2.30 GHz Xeon cores and no other work, Linux 6.18. .NET SDK 11.0.101, Go 1.27.5, hyper 1.13.1 with tokio 1.55.0 built by rustc 1.100.1, Blood 0.0.19, and the proved native build of Rattle. Our libraries are at [0841997](https://github.com/davidfowl/wirelab/commit/0841997b).

[results.csv](results.csv) has all 120 runs and [inline.csv](inline.csv) the 40 with inline completions, which sent 60% as many requests each. The order was shuffled in each round. The origin never used more than 0.72 of its two cores. The load column includes the runs themselves and the build that ended before the first one.

## How it works

[run.py](run.py) compares our C#, Blood and Rattle clients with .NET `HttpClient`, Go `net/http` and hyper. Each sends one request at a time on one connection and checks the status, length and trailer of every reply.

| Case | Request | Reply |
| --- | --- | --- |
| small | GET | 13 bytes |
| large | GET | 64 KiB with a length |
| trailer | GET | Three chunks and a trailer |
| post | POST with 13 bytes | 13 bytes |

[The origin](origin/main.go) answers every client from the same prepared bytes. It has two cores and the client has two others. The main number is the client's CPU time per request, which the runner reads from outside the process after a warmup. The origin's own CPU use is in the table, so that you can see whether it was the limit.

`HttpClient` and Go do more per call than the others: they manage a pool and work from a URL. hyper and our clients get a connected socket.

## Run it

From this folder, with the tools from `env.sh`:

```sh
(cd origin && go build -o origin main.go)
(cd go && go build -o client main.go)
(cd hyper && cargo build --release)
(cd blood && blood build -o client)
dotnet build csharp -c Release
(cd ../../src/rattle && bazel build :client_bench)
python run.py --csv results.csv
```

The Rattle client is [client_bench.rs](../../src/rattle/checks/client_bench.rs). Set `RATTLE_BENCH` to time another build of it. A `rustc` build says nothing about native Rattle.
