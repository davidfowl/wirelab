[Performance experiments](../../README.md) / [Thread pool settings](../threadpool)

# Which garbage collector should a server use?

**Every .NET application in this repository now uses server GC, as Kestrel's project type does by default.** It holds less memory with a few busy connections and more with 1,000 open ones. We found no difference in CPU.

Server GC compared with workstation GC on the C# store. Each cell is the median of the ratios within a round, with the number of rounds in which server GC was higher:

| Workload | Memory after | CPU per request | p99 |
|---|---:|---:|---:|
| 3 B reply, 4 connections | **−17%** (0 of 6) | 0% (3 of 6) | +2% (3 of 6) |
| 64 KiB reply, 4 connections | **−12%** (1 of 6) | +6% (4 of 6) | −4% (2 of 6) |
| 3 B reply, 1,000 open | **+13%** (8 of 10) | +2% (7 of 10) | +5% (6 of 10) |

A second copy of the workstation setup ran in every round to show the noise. Its memory stayed within 2%. Its CPU differed by up to 11% and its p99 by up to 16%, so read nothing into the CPU and p99 columns beyond "no clear change".

| Memory after, MiB | Workstation | Server | Server, not adaptive |
|---|---:|---:|---:|
| C#, 3 B, 4 connections | 55 | 45 | 70 |
| C#, 64 KiB, 4 connections | 51 | 46 | 52 |
| C#, 3 B, 1,000 open | 79 | 92 | 94 |
| Kestrel, 3 B, 4 connections | 91 | 79 | |
| Kestrel, 64 KiB, 4 connections | 92 | 80 | |
| Kestrel, 3 B, 1,000 open | 110 | 126 | |

- **Before the first GET** both hold 38 to 40 MiB, so the collector does not explain the memory at rest.
- **The adaptive mode matters.** .NET turns it on with server GC. Without it, the small replies took 26% more memory than workstation GC.
- **Our earlier comparisons with Kestrel mixed collectors.** Kestrel ran server GC and ours ran workstation GC. That includes [bench/scale](../../scale) and the [history](../../history/RESULTS.md) up to 26 December 2026. [bench/paired](../../paired) used one collector for both.

## Where is it set?

[Directory.Build.props](../../../Directory.Build.props) covers every project here. A library cannot choose the collector for its host, so put this in your own project file:

```xml
<ServerGarbageCollection>true</ServerGarbageCollection>
```

If you mostly hold many quiet connections, measure both. `DOTNET_gcServer=0` switches back without a rebuild.

## What this does not show

- One machine with 20 logical CPUs. The server and the client shared four of them, loopback, about a second per trial. Other work ran on the remaining CPUs during the first run and less of it during the second.
- Memory is resident memory right after the last reply. It is not a peak, and nothing forced a collection.
- The handlers allocate little. An application that allocates a lot can see a different balance.

## Run it

Both stores need a Release build. [trials.csv](trials.csv) has the first run of six rounds, [connections.csv](connections.csv) the ten rounds with 1,000 open connections. The table above takes that row for our server from the second file, except for the setup that is not adaptive, and the Kestrel rows from the first.

```sh
taskset -c 0-3 python -m bench.csharp.collector.run --rounds 6 --case "3 B" --case "64 KiB" --case "1000 open"
taskset -c 0-3 python -m bench.csharp.collector.run --rounds 10 --case "1000 open" \
  --setup "C# workstation" --setup "C# workstation again" --setup "C# server"
```
