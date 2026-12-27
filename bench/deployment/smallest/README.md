# How little memory can the C# server hold?

[Memory #296](https://github.com/davidfowl/wirelab/issues/296) · [Deployment choices](../) · [Raw trials](trials.csv) · [After a collection](collect.csv)

**With server GC, which we use, Native AOT takes it from 57 to 7 MiB with four connections, and from 74–85 to 38 with 1,000.** It needs no other setting. nginx with four workers holds 9 and 10, one nginx process 3 and 4, and Go 13 and 42.

The smallest we reached with 1,000 connections is 21 MiB, with the workstation collector and a small first generation. We keep server GC. Native AOT is a choice of the application, and the library and its defaults did not change.

**Later the same day** one change took the server GC build with 1,000 connections [from 38 to 34 MiB](../../csharp/continuations). The tables below are from before it.

## Results

Medians of five rounds, 27 December 2026. PSS while the connections are still open, right after the last checked reply. Four GETs were in flight in every case.

| Server | Ready MiB | 4 open | 1,000 open | 64 KiB replies, 4 open |
|---|---:|---:|---:|---:|
| nginx, one process | 3.2 | 3.2 | 3.7 | 3.2 |
| **AOT, server GC** | 3.8 | **6.9** | **37.7** | **6.9** |
| AOT, workstation GC, 1 MiB first generation | 3.4 | 6.8 | 20.8 | 7.8 |
| nginx, four workers | 9.1 | 9.1 | 9.6 | 9.1 |
| Go | 5.9 | 12.6 | 41.5 | 12.5 |
| C# as our examples build it | 33.9 | 57.3 | 74.4 | 45.0 |
| The same again | 34.0 | 57.2 | 84.7 | 45.0 |
| The same, workstation GC, 1 MiB first generation | 33.5 | 61.1 | 59.9 | 46.3 |
| AOT, workstation GC, nothing else set | 3.4 | **100.3** | **102.0** | 29.2 |

CPU µs per GET in the same runs:

| Server | 4 open | 1,000 open | 64 KiB |
|---|---:|---:|---:|
| nginx, one process | 11.6 | 14.7 | 17.2 |
| **AOT, server GC** | 14.2 | 13.3 | 21.3 |
| AOT, workstation GC, 1 MiB first generation | 13.2 | 13.8 | 21.4 |
| nginx, four workers | 15.6 | 20.9 | 21.0 |
| C# as our examples build it | 13.8 | 15.5 | 69.1 |
| Go | 36.6 | 41.3 | 86.4 |

With server GC, by the median ratio within a round:

- **Against nginx with four workers** it holds 25% less with 4 connections, in 5 of 5 rounds, and 3.9 times as much with 1,000. It used 13% and 36% less CPU on small GETs, in 5 of 5, and 12% more at 64 KiB.
- **Against one nginx process** it holds twice as much with 4 connections and ten times as much with 1,000. CPU was 10% higher with 4, 10% lower with 1,000 and 24% higher at 64 KiB.
- **Against Go** it holds about half with 4 connections and 9% less with 1,000. It used a quarter to two fifths of the CPU.
- The 69 µs of the normal build at 64 KiB includes compiling. It had 30,000 GETs to warm up, and it needs [more than that](../../scale/README.md).

## Keep server GC, or set the first generation too

With the workstation collector and no size for the first generation, the server grew to 100 MiB, more than the build it replaces. In a separate run it had not collected once after 60,000 GETs. .NET derives that size from the processor cache, and this machine reports 260 MiB. A machine with a small cache may not show this.

Server GC had no such problem. Our example already sets it, so Native AOT is one more line:

```xml
<PublishAot>true</PublishAot>
<ServerGarbageCollection>true</ServerGarbageCollection>
```

An application that must be as small as possible with many connections can set it to `false` and start with `DOTNET_GCgen0size=0x100000`. Never do only the first.

## What fills it?

**Mostly objects nobody uses any more.** A [disposable build](collect.patch) reports the heap and collects on request. PSS in MiB, medians of five starts, with all 1,000 connections checked open in the first four rows:

| Step | [Server GC](collect-server.csv) | [Workstation GC, 1 MiB first generation](collect.csv) |
|---|---:|---:|
| 1,100 GETs | 8.6 | 8.0 |
| 60,000 more | 25.3 | 20.1 |
| 190,000 more | 47.8 | 22.7 |
| Then a full collection | **9.1** | **7.2** |
| Closed, and collected again | 8.0 | 5.7 |

1,000 waiting connections need about 1.5 MiB of heap. Collected, both are below nginx with four workers. .NET does not get there alone. With server GC it ran eight small collections and no full one in all that traffic.

**The 38 MiB above is not a ceiling.** This run served more GETs on more connections and reached 48. We have not looked for where it stops. That belongs to [#9](https://github.com/davidfowl/wirelab/issues/9).

[Other GC settings](knobs.csv), two rounds each with 1,000 open, against 37.7 for server GC and 20.6 for the small setup in the same run:

- Server GC with a 1 MiB first generation: 37.7. With `DOTNET_GCConserveMemory=9` as well: 31.1.
- Workstation GC with first generations from 256 KiB to 4 MiB: 18.0 to 20.6. With conserving: 19.8.
- Turning off the background GC thread did not help: 35.7 in the main series.

We do not collect from the library. A full collection stops every request in the process, and only the application knows when it is quiet. We did not measure that pause.

The goal in #296 was to hold less than nginx at rest and with 1,000 connections. **At rest and with four connections it does, against four workers. With 1,000 it does not.** One nginx process holds less in every case.

## What we got wrong on the way

The [scale client](../../scale/main.go) leaves as soon as it has printed its result, so its connections could be closing while we read memory. A client that only waited was not enough. Go collected the connections it no longer used, and collecting closes them. [Ours](client.py) holds on to them, and the runner fails unless the server has all its sockets. Two earlier series were not used because of this.

## Limits

One machine, loopback, seconds per server, a small store with one item. PSS leaves out what the kernel holds for sockets. No blocking handlers, uploads or slow clients. The protocol tests ran on the normal build, and [an earlier AOT build](../) passed its own checks. This page checks every reply byte and nothing more.

## Run it

Linux 6.18, 4 CPUs of an Intel Xeon at 2.10 GHz, .NET SDK 11.0.101, Go 1.27.5, nginx 1.31.12. Server source at d553c9ba.

```sh
source env.sh
out=$(mktemp -d); app=comparison/boundary/csharp
aot="-c Release --disable-build-servers -r linux-x64 --self-contained -p:PublishAot=true -p:InvariantGlobalization=true -p:CppCompilerAndLinker=g++"
dotnet publish $app -c Release --disable-build-servers -o $out/jit
dotnet publish $app $aot -p:ServerGarbageCollection=true -o $out/aot-server
dotnet publish $app $aot -p:ServerGarbageCollection=false -o $out/aot-work
bash comparison/boundary/build-nginx.sh comparison/sources/nginx $out/ref && cp $out/ref/objs/nginx $out/nginx
go build -o $out/origin comparison/boundary/origin.go
python -m bench.deployment.smallest.client $out/load
python tools/netns.py python -m bench.deployment.smallest.run $out > $out/trials.csv
python -m bench.deployment.smallest.report $out/trials.csv
```

For the table after a collection apply `collect.patch` to a copy of the tree, publish it like `aot-work` into `$out/aot-probe`, and run `bench.deployment.smallest.collect`. For `--server-gc` publish it like `aot-server` into `$out/aot-probe-server`. The other settings are in the `server` column of knobs.csv: `ws` and `srv` name the collector, and the sizes are `DOTNET_GCgen0size`, `DOTNET_GCgen1size` and `DOTNET_GCgen0MaxBudget`.
