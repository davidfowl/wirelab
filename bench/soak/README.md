[Performance experiments](../README.md) / [Memory rules](../../spec/CONNECTIONS.md#what-can-a-connection-hold-besides-its-body)

# Does the server give everything back?

The [first deployment profile](origin/) puts each origin behind nginx
with four vCPUs and 512 MiB. Check the host limits before load and
score missed starts against the proposed service budgets offline.

See the [matched public-library check](held/) for a finite workload that
keeps six uploads incomplete until twenty GETs finish. It runs without
forced collections and records the client scheduling delay.

The [fixed arrival driver](arrivals/) counts steady requests that never
started. Every client made progress in three short trials, yet the
driver missed 111 of 1,800 scheduled starts. Nightly CI keeps its
existing workload.

## Overnight CI

[**Server readiness dashboard**](https://github.com/davidfowl/wirelab/tree/soak-history)
· [Fast checks (CSV)](https://github.com/davidfowl/wirelab/blob/soak-history/checks.csv)
· [Soak attempts (CSV)](https://github.com/davidfowl/wirelab/blob/soak-history/history.csv)
· [Recorder status](https://github.com/davidfowl/wirelab/actions/workflows/soak-dashboard.yml)

The [recorder](dashboard/) keeps validated numeric periods beyond artifact
expiry. It shows failures, missing evidence and changes since the last
passing attempt. The release checklist still requires a specific build
and deployment for every criterion.

[The nightly workflow](../../.github/workflows/nightly-soak.yml) requests
a run at 03:17 UTC daily on `main`. It also accepts manual dispatch on
`main`. It does not run on pushes or pull requests. Keep sustained
workloads out of interactive agent turns. For a quick check use
`python3 -B -m unittest bench.soak.test_nightly`. That replays CSV
rows with a mock driver and opens no listeners.

C# and Blood each have an independent Linux job with the pinned compiler or SDK.
Both call the existing [soak function](run.py) with 20 periods of 30
seconds and the same recovery checks. A failure in either lane fails
the workflow and leaves the other lane running. No retry replaces a
failure. The traffic step has a 20-minute timeout within a 35-minute job.

Inspect the run status and the CSV artifact for each server. Artifact
names include the commit and attempt number. For 14 days the CSV retains
the completed periods, including those before a failure if the upload
step could run. The job status also covers checks after the final period,
such as clean shutdown. Missing or partial results cannot pass. No raw
request or response data is uploaded.

This is a loopback regression check on shared CI. The [native Rattle
adapter](rattle/) runs separately on explicit request. Neither the local
rehearsal nor these jobs establish relative speed or qualify production. [#9](https://github.com/davidfowl/wirelab/issues/9) still
needs a dedicated load generator, deployment budgets and sustained
per-connection progress evidence.

## Does quiet memory level off?

Ten minutes cannot tell a leak from a process that is still settling.
[`hour.py`](hour.py) runs the same traffic for 120 periods and prints the
highest quiet memory in each quarter. A leak keeps rising to the last.
[Start it in CI](../../docs/guide.md#benchmarks-in-ci) with `soak`.
It also runs [Kestrel and Go](peers/) for comparison.

The first hour, at ef9522b3 on 28 December 2026 ([periods](hours/)). Every reply was right.

| | Checked replies | Slowest small GET | Highest quiet memory per quarter, MiB | Peak, MiB | Planned | Limits missed |
| --- | ---: | ---: | --- | ---: | ---: | --- |
| C# | 48.8 million | 737 ms | 84, 90, 85, 88 | 150 | 176 | none |
| Blood | 24.4 million | 39 ms | 31, 32, 32, 33 | 63 | 74 | none |
| Rattle, built with rustc | 77.6 million | 32 ms | 232, 239, 243, 252 | 266 | 67 | peak |

- **C# levels off.** Its lowest quiet reading in ten periods was 77,460 KiB after five minutes and 78,232 at the end. The 39% growth in the short nightly trial was a process still settling.
- **Blood is not flat yet.** Its lowest quiet reading rose from 29,332 KiB to 32,700 over the last 55 minutes, a little in almost every ten periods. It stays inside its limits. A longer run has to show whether it stops.
- **Rattle's number comes from the C library, not from our code.** rustc uses the system allocator, and glibc keeps separate pools for many threads. In eight periods of ten seconds on one machine the quiet memory at the end was 160 MiB. With `MALLOC_ARENA_MAX=1` it was 12, and the server answered 10% more requests. With 4 pools it was 29. The native build has its own allocator and ended at 47. That run was too short to say whether it levels off.

**If you build the Rattle server with rustc on glibc, set `MALLOC_ARENA_MAX=1`.** Later runs in CI use the native build.

**Four hours, at b58b7f21 on the same day** ([periods](hours/)). Again every reply was right. The three servers ran on different machines, so do not compare their counts.

| | Checked replies | Quiet memory, mean of each hour, MiB | Highest, MiB | Peak, MiB | Planned | Limits missed |
| --- | ---: | --- | ---: | ---: | ---: | --- |
| C# | 192.7 million | 73.6, 75.5, 77.1, 78.1 | 87.6 | 146 | 176 | none |
| Blood | 82.2 million | 30.5, 32.3, 34.2, 35.7 | 36.7 | 65 | 74 | none |
| Rattle, built with rustc, one glibc pool | 142.9 million | 27.5, 27.6, 27.8, 27.2 | 40.6 | 68.3 | 66.9 | peak, by 2% |

- **Rattle levels off** at once with a single pool, but went over its planned peak in the last hour.
- **Blood still grows**, by 1.9, 1.8 and 1.5 MiB an hour. It stays inside its limits, but four hours do not show an end. The next section says why.
- **C# grows by 1.9, 1.6 and 1.1 MiB an hour.** That slows down, and each hour is smaller than the one before.

**Four hours again, at f35315b7 on 29 December** ([periods](hours/)). Blood had one glibc pool, and Rattle came from its own compiler for the first time. All 445.3 million replies were right.

| | Checked replies | Slowest small GET | Quiet memory, mean of each hour, MiB | Peak, MiB | Planned | Limits missed |
| --- | ---: | ---: | --- | ---: | ---: | --- |
| C# | 221.1 million | 469 ms | 70.8, 72.3, 74.8, 75.7 | 144 | 176 | none |
| Blood, 64 workers | 58.2 million | 58 ms | 17.1, 17.9, 18.5, 18.5 | 50 | 74 | none |
| Native Rattle, 64 workers | 165.9 million | 38 ms | 61.3, 64.7, 64.9, 65.0 | 99.4 | 65.7 | peak |

- **Blood levels off** with one pool, at half of what it held before.
- **Native Rattle levels off too, but high.** Each worker keeps about 1 MiB of small freed blocks. It went 1.7% over even the [98 MiB that we tell people to allow](../../spec/CONNECTIONS.md#how-much-memory-does-a-server-need) for 64 workers.

**Nobody needs 64 workers.** The soak gave each lane a worker, from when a silent client held one. Now it [holds none](../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection), and we ship 8. The same traffic in short periods of 15 seconds on one 4-core machine:

| | Workers | Replies per period | CPU per reply | p99, small GET | Quiet, MiB | Peak, MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Native Rattle | 64 | 133,000 | 201 µs | 6.5 ms | 47, still rising | 77.7 |
| | 8 | 134,000 | 193 µs | 10.0 ms | 7.3 | 38.2 |
| Blood | 64 | 71,000 | 494 µs | 10.0 ms | 16.7 | 42.8 |
| | 8 | 120,000 | 205 µs | 9.7 ms | 7.5 | 31.4 |

Rattle's rows are means of ten periods and Blood's of the last three of eight. Fewer workers cost Rattle some delay when 16 uploads of 4 MiB arrive at once. `hour.py` now uses the shipped number, and the documented 1 MiB per worker as Rattle's plan. `--workers 64` repeats the old runs. The [ten-minute soak](run.py) and the experiments built on it keep 64.

**Four hours with 8 workers, at 2c46ec75 on 29 December** ([periods](hours/), [run](https://github.com/davidfowl/wirelab/actions/runs/52458067591)). All 324.8 million replies were right. **Blood and Rattle failed it.**

| | Checked replies | Slowest small GET | Quiet memory, mean of each hour, MiB | Peak, MiB | Planned | Limits missed |
| --- | ---: | ---: | --- | ---: | ---: | --- |
| C# | 216.4 million | 280 ms | 64.7, 66.7, 66.5, 68.0 | 138 | 176 | none |
| Blood, 8 workers | 45.0 million | 2.05 s | 7.5, 7.5, 7.5, 7.6 | 35.7 | 40.1 | a small GET over 2 s in 49 of 480 periods, two slow heads |
| Native Rattle, 8 workers | 63.4 million | 107 ms | 9.6, 11.1, 11.6, 11.7 | 45.4 | 41.3 | about one slow head in seven, peak |

- **Blood: a small GET could wait two seconds.** With 64 workers one was always free, so no earlier run could show it. The watchdog left the rest of a batch where it was while later requests went ahead ([#433](https://github.com/davidfowl/wirelab/issues/433), [the rule](../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection)).
- **Rattle: a head that arrives byte by byte could last twice its limit.** It needs a byte to arrive just as the time is up ([#434](https://github.com/davidfowl/wirelab/issues/434)).
- **Rattle's peak went 4 MiB over its plan.** It rose in small steps for three hours. We changed the plan and [what we tell people to allow](../../spec/CONNECTIONS.md#how-much-memory-does-a-server-need), not the server: 6 MiB more, whatever the number of workers.
- **Both bugs are fixed.** Each has a test that fails without its fix. The next run repeats the four hours.

**The same four hours with the fixes, at 4884ec8d on 29 December** ([periods](hours/)). All 243.9 million replies were right, and **Blood and Rattle kept every limit**.

| | Checked replies | Slowest small GET | Quiet memory, mean of each hour, MiB | Peak, MiB | Planned | Limits missed |
| --- | ---: | ---: | --- | ---: | ---: | --- |
| C# | 97.5 million | 533 ms | 73.6, 76.1, 78.2, 79.7 | 151 | 176 | threads, in 4 of 480 periods |
| Blood, 8 workers | 63.0 million | 118 ms | 7.9, 8.2, 8.5, 8.5 | 37.6 | 40.1 | none |
| Native Rattle, 8 workers | 83.4 million | 103 ms | 9.2, 10.9, 12.4, 12.7 | 44.6 | 47.3 | none |

- **Both bugs stayed away.** Blood's slowest small GET took 118 ms where it had been two seconds, and no slow head outlived its limit.
- **C# failed on its threads, and we changed the rule after seeing that.** It allowed four threads more than after the first period, and 32 to 35 were there four times instead of at most 31. None stayed: the mean was 26.3 in the first hour and 25.8 in the last. .NET adds threads in a burst and retires them later, and one count cannot tell that from a leak. The soak now fails C# if the extra threads are still there two periods later. [A test](test_nightly.py) checks that a thread lost in every period still fails. By the new rule this run passes.
- **C# still grows at rest,** by 2.5, 2.1 and 1.5 MiB an hour. It slows down each hour, as in the first long run, but we have not seen it stop.
- **Go** took the same traffic for four hours on another machine: 123.9 million replies, all right, 12.2 MiB at rest from the first hour to the last and 115 at its peak.

**Four hours of the sixth release candidate, 1b9c934e, on 31 December** ([run](https://github.com/davidfowl/wirelab/actions/runs/52860757146), [periods](hours/)). All 311.6 million replies were right, and **all three servers kept every limit in all 480 periods**. Each server had its own machine, so do not compare their counts or times.

| | Checked replies | Slowest small GET | Quiet memory, mean of each hour, MiB | Peak, MiB | Planned | Limits missed |
| --- | ---: | ---: | --- | ---: | ---: | --- |
| C# | 194.9 million | 925 ms | 99.9, 102.4, 103.3, 104.6 | 172 | 176 | none |
| Blood, 8 workers | 64.6 million | 114 ms | 7.9, 8.3, 8.3, 8.3 | 36.5 | 40.1 | none |
| Native Rattle, 8 workers | 52.0 million | 106 ms | 10.6, 12.2, 12.9, 13.2 | 44.9 | 47.3 | none |

- **Blood is level** from the second hour. Rattle's growth falls each hour, to 0.3 MiB in the last. C#'s was 1.3 MiB in the last.
- **C# came within 4 MiB of its plan,** and held about 25 MiB more at rest than in the run above. The difference was there after the first 30 seconds, so it is not growth.
- **How much C# holds at rest differs from one process to the next.** We started each version 14 times in turn on one 4-core machine, for one to three minutes of the same traffic ([all runs](hours/csharp-fresh.csv)). At 4884ec8d the processes held 55 to 83 MiB at rest, median 62. At e10a18f8, with the same server code as the candidate, they held 57 to 96, median 68. Twenty of the 28 stayed within 5 MiB all the time. One newer process read 66 MiB once between readings of 55 to 59, and that alone failed the growth limit of its three-minute run. So one process cannot tell two builds apart, and these runs do not show that the newer code needs more. The soak's 100 MiB is above all 28, and we did not repeat it on that machine.

**Four hours of C# with Native AOT, at ec1c34ea on 31 December** ([run](https://github.com/davidfowl/wirelab/actions/runs/52909197632), [periods](hours/csharp-aot-ec1c34ea-4h.csv)). The server code is that of the sixth candidate. All 99.9 million replies were right and the slowest small GET took 49 ms. **It missed two limits.**

| | Quiet memory, mean of each hour, MiB | Periods above 25 MiB in each hour | Peak, MiB | Planned | Limits missed |
| --- | --- | --- | ---: | ---: | --- |
| C#, Native AOT | 18.3, 19.8, 20.3, 21.7 | 4, 8, 14, 25 | 98.1 | 128 | growth, and threads in 6 of 480 periods |

- **It holds a fifth of what the JIT build held** after four hours, and stays 30 MiB below its plan. The peak did not move after the first 35 minutes.
- **We have not seen it level off.** The highest reading rose from 28.9 to 32.2 MiB between the halves, 11% where we allow 10. That is one reading, but the hourly means and the number of high readings rise as well.
- **The extra threads went away.** The process had 22 threads at first, and in two spells of a few minutes 27 to 34. It had 23 at the end. The limit starts from the first count, which was 27 with the JIT build and 22 here, so the same number of threads fails sooner. We leave both limits as they are and count this as a miss.

**An hour after the change to how a reply ends, at 7b863a8a on 1 January 2027** ([run](https://github.com/davidfowl/wirelab/actions/runs/53086975072), [periods](hours/)). All three servers now [reset a reply that the client stopped reading](../../spec/TEARDOWN.md#what-if-we-give-up-on-a-reply), and had not run this long with it. All 107.1 million replies were right, and **all three kept every limit in all 360 periods**. Each server had its own machine, so do not compare their counts or times.

| | Checked replies | Slowest small GET | Quiet memory, mean of each quarter, MiB | Peak, MiB | Planned | Limits missed |
| --- | ---: | ---: | --- | ---: | ---: | --- |
| C#, Native AOT | 45.7 million | 34 ms | 19.9, 19.2, 18.9, 20.0 | 89.4 | 128 | none |
| Blood, 8 workers | 21.3 million | 102 ms | 7.6, 8.0, 8.0, 8.0 | 35.8 | 40.1 | none |
| Native Rattle, 8 workers | 40.1 million | 35 ms | 11.0, 11.8, 12.0, 12.2 | 43.1 | 47.3 | none |

- **The soak uses the new rule.** Six of its clients ask for 100 MB and never read. The server gives up after two seconds and the client only leaves after three. The soak does not count the resets. [A test on the wire](../../spec/TEARDOWN.md#what-if-we-give-up-on-a-reply) checks those.
- **The whole upload budget was free again** after every period, and no socket or thread was left over.
- **One hour does not settle whether C# levels off.** It showed no growth here. The four hours above did.

**An hour beside Go, at 819e2e5d** ([periods](hours/)), our first release candidate. It has the same two bugs. The servers ran on different machines, so do not compare their counts or times.

| | Checked replies | Slowest small GET | Quiet memory, mean of each quarter, MiB | Peak, MiB | Limits missed |
| --- | ---: | ---: | --- | ---: | --- |
| C# | 55.2 million | 312 ms | 59.1, 59.7, 59.8, 60.6 | 129 | none |
| Blood, 8 workers | 20.9 million | 2.03 s | 7.6, 7.9, 8.2, 8.4 | 35.8 | a small GET over 2 s in 10 of 120 periods, two slow heads |
| Native Rattle, 8 workers | 11.5 million | 66 ms | 9.0, 10.5, 10.9, 11.5 | 42.8 | slow heads, peak |
| Go | 22.7 million | 85 ms | 12.0, 11.7, 11.7, 11.8 | 106 | none. It has no memory plan of ours |

At rest Blood holds less than Go, Rattle about the same and C# five times as much. At its peak C# needs a little more than Go, and Blood and Rattle less than half.

### What makes one C# process hold more than another?

**Native memory of the runtime, and Native AOT needs hardly any of it.** We read the memory maps of 14 quiet processes. Files, JIT code and the managed heap came to about 48 MiB in all but one. glibc's pools held 7 to 54 MiB, and the total followed them. Then we started four combinations eight times each in turn, for 30 seconds of traffic on one 4-core machine ([all runs](hours/csharp-builds.csv)). The JIT is .NET's compiler, which `dotnet run` and `dotnet build` leave in the process.

| Build | glibc pools | At rest, MiB | Peak, MiB | Server CPU per reply, median |
| --- | --- | ---: | ---: | ---: |
| JIT | default | 56 to 89 | 130 to 150 | 324 µs |
| JIT | one | 64 to 85 | 120 to 145 | 307 µs |
| Native AOT | default | 15 to 26 | 74 to 81 | 257 µs |
| Native AOT | one | 15 to 21 | 69 to 79 | 253 µs |

- **One pool does not help C#.** With Blood it does.
- **Every C# number above this section comes from the JIT build,** although we recommend [Native AOT](../../src/csharp/Http11/README.md). From now on `hour.py` runs what we recommend when asked for `C# AOT`, and CI asks for that. The nightly soak keeps the JIT build, for those who use it.
- **The CPU includes the start,** where the JIT is at work. Once warm, AOT still needed less: 209 to 215 µs per reply against 220 to 255, in three runs each of the last four of eight periods of 20 seconds, on one quiet 4-core machine ([periods](hours/csharp-aot-warm.csv)). Two of the three AOT runs missed the growth limit there, at 21 to 26 MiB.
- **Three of the 16 runs with Native AOT missed the growth limit** of 10%, by going from about 16 MiB to 18 or 21. At that size a reading or two is enough. These runs are too short to call it a leak or to rule one out. [Four hours](#does-quiet-memory-level-off) did not settle it.

### Why does Blood grow?

**It is not a leak. glibc keeps freed memory in separate pools for the threads, and `MALLOC_ARENA_MAX=1` stops the growth.** After every 8 seconds of traffic we waited until the server was quiet and [counted](pools/) what it had allocated and not freed. Resident MiB, with 64 workers and up to three servers at once on one 4-core machine:

| Traffic | First quiet moment | 11th | Last | Periods |
| --- | ---: | ---: | ---: | ---: |
| Small and large requests from 20 clients | 17.2 | 18.1 | 19.3 | 70 |
| Clients that disconnect | 19.1 | 20.0 | 20.3 | 70 |
| Slow uploads | 10.3 | 11.2 | 12.2 | 70 |
| Clients that stop reading | 12.8 | 13.8 | 13.9 | 70 |
| Bursts of large uploads | 14.5 | 16.3 | 16.3 | 70 |
| All of it | 22.5 | 26.0 | 26.8 | 60 |
| All of it, one pool | 14.1 | 16.0 | 16.1 | 60 |

- **In use at rest:** 0.5 to 0.6 MiB in about 950 blocks, the same in the first period and in the 60th, while about 20 MiB were resident outside files and stacks.
- **What it costs:** nothing that we could measure. The benchmark's five cases ran ten times each with and without the setting ([medians](pools/speed.txt)). CPU per reply was between 6% lower and 2% higher, and neither side won more than seven rounds of ten. At 1 MiB one pool served 9% less while we compiled on the same machine, and the same amount when we repeated it alone.

**Set `MALLOC_ARENA_MAX=1` for a Blood server on glibc.** The library cannot set it for the host. With it, four hours [end level](#does-quiet-memory-level-off).

## What does a cold C# process do?

It can keep one request waiting while it serves thousands of others. We ran this workload for six seconds on a fresh process, 15 times each, with server and clients on the same two CPUs of a shared machine.

| C# build | Slowest small GET, median | Worst | Runs with a failed request | Peak RSS |
| --- | ---: | ---: | ---: | ---: |
| `dotnet build` | 1,560 ms | 1,996 ms | 3 | 102 to 125 MiB |
| The same with `DOTNET_TC_QuickJitForLoops=0` | 253 ms | 335 ms | 0 | 96 to 111 MiB |
| Native AOT | 175 ms | 302 ms | 0 | 49 to 69 MiB |

A request failed when it waited past the host's two-second deadline and the server closed the connection. The stall comes only in the first period, and also with .NET's own socket code in place of [ours](../../src/csharp/SocketWatch.cs). .NET first compiles a method with a loop quickly and replaces it later. Turning that off removes the stall. We have not found which method it is. Blood stayed under 75 ms in three runs and native Rattle under 55.

**Publish with [Native AOT](../scale/README.md#c-compiled-ahead-of-time), as we recommend.** Otherwise send a new process some traffic of your own before clients reach it. The [short leak check](../../evidence/check-soak.py) turns the setting off, because it has no time to warm up. The nightly run keeps the defaults.

## Workload

`run.py` sends a mix of traffic to one server process for 30 seconds, disconnects every client and looks at what the server still holds. It does this 20 times without restarting the server.

| Lanes | What they do |
| ---: | --- |
| 20 | Good clients on reused connections. 70% small GETs, 15% streamed downloads up to 1 MB, 15% uploads up to 300 KB with a length or chunks. Every reply is compared in full |
| 6 | Send a request head one byte every 100 ms. The server must cut them off at its two-second deadline |
| 6 | Ask for 100 MB, never read it and reset after three seconds |
| 8 | Reset in the middle of an upload or a download |
| 16 | Upload 4 MiB each at the same moment, half of them in chunks, 64 MiB against a 32 MiB budget |

Each of the 20 steady clients must complete at least one checked request
in **every** period. A burst success or a refused upload cannot count for
a steady client. A client can reconnect. The check therefore says nothing
about progress on any one connection. [Two controls](progress/) show why
the total alone cannot establish this.

This requirement applies with and without `--resources`. The nightly
driver now enables these readings. It saves the steady client count,
minimum and maximum, both process CPU times, active duration and RSS
before settling. The [dashboard](dashboard/#how-much-cpu-did-each-process-use)
checks all 20 results were present and the minimum was positive.
Older CSVs cannot establish this.

Each lane has a worker, so a slow reply never means waiting for a free one. [The limits](https://github.com/davidfowl/wirelab/issues/42) were posted before the long run. One of them changed after the first trials, and the issue says why.

## Ten minutes each at e4979c5

| | Limit | C# | Blood |
| --- | --- | ---: | ---: |
| Good requests answered | | 3,118,913 | 6,306,312 |
| Wrong or missing replies | 0 | 0 | 0 |
| Uploads refused with 503 | Only uploads | 5,942 | 7,372 |
| Resets and slow or stalled peers | | 171,252 | 166,784 |
| Slowest small GET | 2 s | 115 ms | 43 ms |
| Peak RSS | 176 MiB for C#, 71 MiB for Blood | 159 MiB | 54 MiB |
| Quiet RSS, highest in the first and second half | 10% growth | 84.9, 84.9 MiB | 25.7, 26.5 MiB |
| Body budget free after each period | All of it | All | All |
| Extra sockets and threads after each period | 0 | 0 | 0 |

[Raw samples](results.csv). C# ran with the heap limit from the [memory rule](../../spec/CONNECTIONS.md#how-much-memory-does-a-server-need), and its quiet RSS follows a forced collection.

**What this does not show.** The clients, both servers and other builds shared one four-CPU machine, and clients and servers used loopback. The counts are not a speed comparison, and the C# and Blood runs did not have the same load beside them. A leak of less than 10% in five minutes would pass. The client never confirms that a stalled download was cut at the write deadline. The e4979c5 run excluded Rattle.

The posted limit allowed no extra thread, and this run met it. In later runs the .NET thread pool grew by one by itself, so the driver now allows C# four. #40 changed the C# library after this run. Twelve shorter periods on both builds settled at the same 83.5 to 83.7 MiB.

## Again at ed39e85

The listeners changed after that run, so we repeated it. They now [close idle connections for waiting clients](../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot), and the drain after a reply has [no byte limit](../../spec/TEARDOWN.md#why-is-there-no-byte-limit).

| | C# | Blood |
| --- | ---: | ---: |
| Good requests answered | 3,781,436 | 4,353,388 |
| Wrong or missing replies | 0 | 0 |
| Slowest small GET | 164 ms | 73 ms |
| Peak RSS | 161 MiB | 57 MiB |
| Quiet RSS, highest in the first and second half | 88.6, 89.3 MiB | 25.3, 25.8 MiB |

Both kept every limit above. [Raw samples](results-5829569.csv). A Rattle compiler build used about two of the four CPUs throughout, so do not compare the counts with the first run. Every lane has its own worker here, so this run never needed to close an idle connection. The [idle slot test](../../tests/library/idle_slots.py) covers that.

```sh
source env.sh
dotnet build bench/soak/csharp -c Release
(cd bench/soak/blood && blood build -o soak)
python -m bench.soak.run
python evidence/check-soak.py
```

## What does the short leak check catch?

The [last command](../../evidence/check-soak.py) checks the original libraries
before changing temporary copies. It must catch a missing budget byte per
upload in both libraries, open sockets in C# and 4 KiB kept per connection
in C#. Each change must trip its intended limit. One earlier run found
[a lost connection slot](https://github.com/davidfowl/wirelab/issues/43)
in the C# library itself.

**Why warm up for a minute?** On [44490cc5, part 2](https://github.com/davidfowl/wirelab/actions/runs/52722899160/job/163258782711)
both unmodified C# processes missed the 10% quiet RSS limit. Each got only
12 seconds of busy warmup. The second started from scratch. Neither
observed what happened next in the first process.

| Process | Warmup RSS, KiB | First half, KiB | Second half, KiB | Peak, KiB |
|---|---|---|---|---:|
| First | 61320, 61928 | 64852 | 73908, 68808 | 125156 |
| Second | 61504, 60864 | 61864, 61652 | 67128, 63396, 74308 | 123372 |

[#489](https://github.com/davidfowl/wirelab/issues/489) gives one clean
C# process ten six-second busy periods, then nine that are compared.
A miss stops the check. The 180,224 KiB
peak limit, reply checks and budget accounting still apply during warmup.
Socket and thread counts still use the third period as their baseline.
The temporary app also reports occupied heap (heap size less fragmentation)
and GC committed bytes after each full collection. Neither explains all
resident pages. Only RSS was available for the two failures above.

**Why compare averages?** Quiet RSS went up and down by several MiB in
[15 recorded runs](levels.json) of the unmodified build, four at a time on
four CPUs, and showed no trend. The highest reading of a group is then
decided by one jump. We drew 200,000 comparisons from those readings at
random. Each number is how often a server without a leak fails.

| Compared | Highest | Average |
|---|---:|---:|
| Three periods with three | 2.2% | 0.5% |
| Four periods with five | | 0.08% |

The [rule](level.py) compares the average of the first four with that of
the last five. On the recorded runs it gives -6% to 6% without a leak and
27% to 32% with 4 KiB kept per connection. The highest readings blamed
three of the 15. The nightly run still compares highest readings, of ten
periods each.

**How do we know the leak ran?** The first local trial of the longer
warmup on .NET 11.0.101 kept its RSS maxima at 73,672 and 71,660 KiB.
That draft moved the socket and thread baselines too. It caught the
budget and socket changes, then the 4 KiB fixture exhausted
the 96 MiB heap. A crash cannot establish that the RSS check works.

The [revised test](test_nightly.py) catches early socket and thread steps
even during RSS warmup. The Blood control and the deliberate leaks keep
two warmup periods and three scored periods, nine scored for the 4 KiB
case. That case starts with four clean scored periods. During the last
five, each new connection keeps 4 KiB up to a total of 6,144 blocks
(24 MiB of data). The driver checks the block counts and requires the
RSS limit to trip. This tests a bounded increase. Smaller, gradual leaks
can escape it. The nightly and [small origin](origin/) checks have
separate clocks and budgets.

### Local result with averages

One run on the same kind of machine, with nothing beside it. All four
changes were caught.

| C# | First four, average KiB | Last five, average KiB | Change | Peak, KiB |
|---|---:|---:|---:|---:|
| Original library | 62,204 | 61,306 | -1.4% | 128,572 |
| Retain 4 KiB | 62,347 | 81,870 | +31.3% | 140,412 |

### Local result with the highest of three

One private loopback run per library on a shared four-CPU quota.
.NET 11.0.101 used server GC with four processors. Both clean controls
passed and each of the four changes tripped its intended limit. Blood
0.0.19 peaked at 53,132 KiB against 73,560 KiB.

| C# | First quiet RSS maximum, KiB | Second maximum, KiB | Change | Peak, KiB |
|---|---:|---:|---:|---:|
| Original library | 66,892 | 69,812 | +4.4% | 138,820 |
| Retain 4 KiB | 71,840 | 86,000 | +19.7% | 144,136 |

In the six scored clean samples the occupied heap ranged from 4,358
to 12,455 KiB. The altered build kept 0, 0, 0, 0, 1,164, 2,586 and
3,745 blocks. Its occupied heap ended at 28,875 KiB. We replayed
these counts after tightening the check to require growth in each
active period until the cap. This control cannot establish what caused
the two hosted misses. The next [strict run](https://github.com/davidfowl/wirelab/issues/482)
must check the selected revision.
