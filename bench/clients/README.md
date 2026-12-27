# How fast are our clients next to others?

On small requests Rattle and Blood cost about the same CPU as hyper, and less than a third of what Go's client uses. Our C# client costs a little less than `HttpClient` by default, although it should cost much less because it does less.

CPU time per request in µs, median of five runs, with the lowest and highest:

| Client | small | trailer | post | large | Small GETs per second | Peak MiB, small |
|---|---:|---:|---:|---:|---:|---:|
| hyper | 31 (29 to 35) | 33 (32 to 36) | 32 (30 to 34) | 42 (35 to 44) | 16,327 | 2.5 |
| Rattle | 31 (26 to 32) | 29 (27 to 33) | 32 (31 to 37) | 49 (41 to 52) | 16,294 | 0.6 |
| Blood | 34 (31 to 36) | 36 (33 to 36) | 35 (33 to 37) | 45 (40 to 52) | 16,421 | 1.9 |
| C# | 103 (95 to 116) | 112 (99 to 116) | 97 (94 to 115) | 162 (152 to 189) | 13,722 | 47.0 |
| C# before runtime async | 112 (107 to 139) | 116 (110 to 131) | 115 (91 to 123) | 170 (165 to 184) | 12,703 | 47.9 |
| HttpClient | 112 (91 to 121) | 122 (104 to 130) | 126 (114 to 139) | 187 (179 to 194) | 12,845 | 54.5 |
| Go net/http | 113 (102 to 117) | 120 (106 to 135) | 117 (109 to 127) | 218 (212 to 235) | 8,933 | 12.9 |

**Read this first.** This is one connection with one request at a time on loopback. Our Blood and Rattle clients block a thread in the read. The others wait through an event loop, which costs extra here and pays off with many connections. [Our pools beside theirs](pool) covers up to 64 callers.

**Compare within this table only.** Go and hyper have not changed since the first run of this page, but both cost over half as much again on small requests here. The virtual machine was slower.

- **C# and `HttpClient`** overlap on the small GET and the trailer. C# is ahead on 64 KiB. On the POST the ranges barely overlap.
- **Go** used more CPU than Rattle, Blood and hyper in every case, and more than C# on 64 KiB.
- **.NET memory** is about a third of the first run. Between the two runs every .NET program here moved to [server GC](../csharp/collector).

## Did runtime async help the client?

Yes, a little. [The library now uses it](../csharp/runtime_async). In each round both C# builds ran the same cases in a shuffled order. The new one used less CPU in 15 of 20 pairs, and in 17 of 20 with inline completions. The gain is smaller than the spread between rounds, so do not quote it as a fixed percentage. On 64 KiB replies we saw no clear change: it won three of five pairs in each run.

## Where does the time go in .NET?

A large part is handing each reply from one thread to another. With `DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS=1` both clients got cheaper:

| Client | small | trailer | post | large |
|---|---:|---:|---:|---:|
| C# | 55 (51 to 57) | 66 (59 to 68) | 61 (58 to 66) | 68 (65 to 73) |
| C# before runtime async | 68 (61 to 72) | 70 (66 to 74) | 68 (64 to 74) | 70 (68 to 82) |
| HttpClient | 49 (48 to 53) | 67 (65 to 73) | 53 (51 to 54) | 83 (77 to 98) |

That setting is only safe if [no callback ever blocks its thread](../csharp/threadpool). C# is still behind `HttpClient` on the POST, and probably on the small GET. The first run also had it far behind on 64 KiB replies. That did not repeat, with or without runtime async. [#271](https://github.com/davidfowl/wirelab/issues/271) follows up.

## What was measured?

26 December 2026, on a virtual machine with four cores and no other work, Linux 6.18. .NET SDK 11.0.101, Go 1.27.5, hyper 1.13.1 with tokio 1.55.0 built by rustc 1.100.1, Blood 0.0.19, and the proved native build of Rattle. Our libraries are at [858922cb](https://github.com/davidfowl/wirelab/commit/858922cb). "C# before runtime async" is the same benchmark at [fb96d8db](https://github.com/davidfowl/wirelab/commit/fb96d8db), where the library still used compiler-generated state machines.

[results.csv](results.csv) has all 140 runs and [inline.csv](inline.csv) the 60 with inline completions, which sent 60% as many requests each. They call the older build `C# main`. The order was shuffled in each round. The origin never used more than 0.81 of its two cores. The load column includes the runs themselves and the build that ended about half a minute before the first one.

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
