# How fast are our clients next to others?

On small requests Rattle and Blood cost about the same CPU as hyper, and less than a third of what Go's client uses. Our C# client is level with Go and with `HttpClient` on a small GET by default. With .NET's inline completions it comes close to hyper.

CPU time per request in µs, median of five runs, with the lowest and highest:

| Client | small | trailer | post | large | Small GETs per second | Peak MiB, small |
|---|---:|---:|---:|---:|---:|---:|
| Rattle | 22 (21 to 23) | 23 (22 to 26) | 26 (25 to 27) | 40 (37 to 41) | 22,920 | 0.6 |
| hyper | 23 (23 to 24) | 26 (24 to 28) | 23 (22 to 25) | 32 (30 to 35) | 21,626 | 2.5 |
| Blood | 25 (23 to 26) | 26 (24 to 29) | 25 (24 to 26) | 40 (34 to 49) | 22,812 | 1.9 |
| Go net/http | 81 (73 to 90) | 90 (82 to 101) | 87 (86 to 93) | 180 (166 to 211) | 12,091 | 13.0 |
| C# | 86 (75 to 98) | 85 (84 to 90) | 88 (84 to 95) | 151 (147 to 161) | 15,633 | 47.6 |
| HttpClient | 86 (83 to 94) | 90 (87 to 91) | 97 (87 to 101) | 184 (168 to 196) | 15,242 | 55.0 |

**Read this first.** This is one connection with one request at a time on loopback. Our Blood and Rattle clients block a thread in the read. The others wait through an event loop, which costs extra here and pays off with many connections. [Our pools beside theirs](pool) covers up to 1,000 callers.

**Correction.** The [earlier table](https://github.com/davidfowl/wirelab/blob/24ed1c68/bench/clients/README.md) gave .NET 20,000 requests of warmup, too few for it to [finish compiling](pool#why-did-net-look-slower-before). It now gets 200,000. All clients ran again, and the machine was faster than last time.

- **C# and `HttpClient`** overlap on the three small requests. C# is ahead on 64 KiB.
- **Go** used more CPU than Rattle, Blood and hyper in every case, and more than C# on 64 KiB.
- **On 64 KiB** Rattle and Blood are behind hyper.

## Where does the time go in .NET?

Most of it is handing each reply from one thread to another. With `DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS=1` both clients cost about a third on small requests:

| Client | small | trailer | post | large |
|---|---:|---:|---:|---:|
| C# | 28 (26 to 29) | 28 (26 to 31) | 31 (30 to 35) | 60 (57 to 62) |
| HttpClient | 28 (27 to 35) | 30 (29 to 33) | 30 (27 to 31) | 77 (75 to 90) |

That setting is only safe if [no callback ever blocks its thread](../csharp/threadpool). It applies to the whole process, so the application has to choose it, not our library.

## Which system calls does a request need?

Counting them showed two wastes in all or some of our clients. The C# client no longer has them ([#271](https://github.com/davidfowl/wirelab/issues/271)). Rattle and Blood still do ([#328](https://github.com/davidfowl/wirelab/issues/328)).

| Client | Sends for a small POST | Reads for a 64 KiB reply |
|---|---:|---:|
| hyper | 1 | 1 |
| Go net/http | 1 | 9 |
| HttpClient | 1 | 11 |
| **C#, now** | 1 | 4 to 5 |
| C#, before | 2 | 10 |
| Blood | 1 | 11 |
| Rattle | 2 | 9 |

- **A short body now leaves with its head.**
- **A long reply with a length is read straight into its body.** The last 4 KiB still go through the ordinary buffer, which has room to spare. So the client sees bytes sent past the end before it uses the connection again. A length alone claims at most 32 KiB until half of the body is here.

CPU per request in µs, median of paired rounds. "Copy" is the old build again, to show the noise:

| | Before | Copy | Now | Now is lower in | HttpClient |
|---|---:|---:|---:|---:|---:|
| post, inline completions | 26.6 | 26.0 | **23.2** | 5 of 5 | 25.8 |
| large, inline completions | 48.0 | 51.0 | 45.5 | 4 of 5 | 64.5 |
| large, default | 134 | 142 | 126.5 | 4 of 5 | 172 |
| post, default, first run | 74.4 | 75.6 | 88.4 | 1 of 5 | 78.0 |
| post, default, repeated | 75 | 76 | 75 | 5 of 9 | |

Only the POST with inline completions gains more than the noise. By default waking a thread costs far more than a send, and the two runs disagree. **The tables above are from before this change.** [calls.py](calls.py) counts the calls, [calls.csv](calls.csv) has every round, and [altered builds](../../evidence/check-long-replies.py) test the rules.

Where the rest goes with inline completions, from `perf`: of 28 µs for a POST the kernel takes 20 and our library 3. Of 52 µs for 64 KiB the kernel takes 36, the garbage collector 7 for the array the caller keeps, and our library 7.

## Did runtime async help the client?

Yes, a little. [The library now uses it](../csharp/runtime_async). An [earlier run](https://github.com/davidfowl/wirelab/blob/24ed1c68/bench/clients/README.md#did-runtime-async-help-the-client) compared both builds in shuffled rounds with the shorter warmup. The new one used less CPU in 15 of 20 pairs, and in 17 of 20 with inline completions. The gain was smaller than the spread between rounds. We have not repeated it with the longer warmup.

## What was measured?

27 December 2026, on a virtual machine with four cores and no other work, Linux 6.18. .NET SDK 11.0.101, Go 1.27.5, hyper 1.13.1 with tokio 1.55.0, Blood 0.0.19, and the proved native build of Rattle. Our libraries are at [edf507cb](https://github.com/davidfowl/wirelab/commit/edf507cb).

[results.csv](results.csv) has all 120 runs and [inline.csv](inline.csv) the 40 with inline completions. The order was shuffled in each round. The origin never used more than 0.72 of its two cores.

## How it works

[run.py](run.py) compares our C#, Blood and Rattle clients with .NET `HttpClient`, Go `net/http` and hyper. Each sends one request at a time on one connection and checks the status, length and trailer of every reply.

| Case | Request | Reply |
| --- | --- | --- |
| small | GET | 13 bytes |
| large | GET | 64 KiB with a length |
| trailer | GET | Three chunks and a trailer |
| post | POST with 13 bytes | 13 bytes |

[The origin](origin/main.go) answers every client from the same prepared bytes. It has two cores and the client has two others. The main number is the client's CPU time per request, which the runner reads from outside the process after a warmup of 20,000 requests, or 200,000 for .NET. The origin's own CPU use is in the table, so that you can see whether it was the limit.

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
