[Performance experiments](../README.md) / [Memory rules](../../spec/CONNECTIONS.md#what-can-a-connection-hold-besides-its-body)

# How much memory can one connection hold?

[Native Rattle](rattle/) measures idle peers with eight workers and
blocked handlers with 162. Its process RSS grew by 224 KiB between
32 and 512 idle peers after one small GET. The C# and Blood runs below
used different builds, worker settings and sampling methods.

`run.py` opens 32 connections, brings every one to the same state and reads the server's RSS. It repeats with 160 in a new process. The difference divided by 128 is the cost of one connection, without the fixed cost of the process.

| State | What each connection has done |
| --- | --- |
| `idle` | Finished one small request, then stayed open |
| `downloaded` | Finished a 1 MiB response, then stayed open |
| `uploaded` | Finished a 16 MiB upload, one connection at a time, then stayed open |
| `head` | Sent a request head of exactly 65,536 bytes. The handler is waiting |
| `trailers` | Sent a small head and exactly 65,536 bytes of trailers. The handler is waiting |
| `full` | Sent both, received a 63 KiB response head and one byte. The producer is waiting |

The states with fields run twice, with 96 short fields and with 15 long ones. `head` and `trailers` first check that one more byte is refused, so the test cannot stop short of the limit. The driver asks the server how many exchanges it holds before it reads the memory. For C# it then forces a collection and reads the heap and RSS again.

[results.csv](results.csv) has five trials on a shared four-CPU Linux machine with glibc 2.39. `--report bench/connection_ceiling/results.csv` prints the medians.

Two results led to other work. A Blood worker kept its largest body until [#39](https://github.com/davidfowl/wirelab/issues/39). It still keeps 1.1 MiB in `downloaded`, because the handler builds that body itself. The run stops at 160 connections because Blood [refuses more than 190 workers](../../src/blood/README.md#how-many-workers-can-i-ask-for) on this machine. Every connection has received a reply or reached its handler before we measure, so none is still waiting to be accepted.

```sh
source env.sh
dotnet build bench/connection_ceiling/csharp -c Release
(cd bench/connection_ceiling/blood && blood build -o ceiling)
python -m bench.connection_ceiling.run --csv scratch.csv
```

## How much do 10,000 idle connections cost?

We ran [the C# probe](csharp/Program.cs) built with .NET SDK 11.0.101 and running on .NET 11.0.1 at [885d3ef](https://github.com/davidfowl/wirelab/commit/885d3ef) in three fresh processes on Linux. The probe uses one-hour phase deadlines and a one-byte body limit. Each client must receive a complete HTTP response, stay connected for a quiet second at capacity and successfully reuse its socket. All 10,000 did so in every run. Merely connecting would count clients still in the kernel queue.

| Median of three runs | 128 acknowledged | 10,000 acknowledged | Increase per occupied slot |
|---|---:|---:|---:|
| Process RSS before collection | 45,196 KiB | 269,292 KiB | 22.7 KiB |
| Process RSS after collection | 45,052 KiB | 247,804 KiB | 20.5 KiB |
| Managed heap after collection | 10,078,944 B | 195,918,008 B | 18.4 KiB |

[Raw samples](idle.csv) include elapsed and process CPU time. The median quiet second used 43 ms of server CPU just after collection. For each slope, subtract that process's baseline and divide by 9,872. Both samples have 10,000 configured slots. Filling a slot replaces a pending accept with a live connection. RSS excludes kernel socket memory, and a quiet second does not measure sustained load.

### Who gets displaced?

[nginx](../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot) limits each pass to 32 reusable connections. Previously, lifting the C# ceiling alone would let one pass retire 1,249 of 9,999 eligible peers. The [watcher](../../src/csharp/IdleSlots.cs) now keeps the 32 oldest candidates in a fixed stack buffer. It rechecks the queue before closing any and checks each slot's idle timestamp again. The measured build limited each scan. A later [delayed-release test](../../spec/CONNECTIONS.md#why-did-one-waiter-displace-30-peers) showed that two scans could spend that allowance twice for one arrival. The current watcher defers a second selection while the first is unresolved. These historical measurements predate that change.

| Active uploads | Eligible peers | Retired per run | New client's first reply, range |
|---:|---:|---:|---:|
| 1 | 9,999 | 32 | 45–96 ms |
| 9,999 | 1 | 1 | 24–111 ms |

The [driver](idle.py) waits for 100 Continue on every active upload before connecting the extra client. No connection retired before the waiter arrived. All active uploads finished and every surviving connection answered another GET. The smaller [idle tests](../../tests/library/idle_slots.py) check age ordering separately. The large runs establish these two schedules at 10,000, without qualifying 16,384 connections, default deadlines, shutdown or arbitrary workloads.

```sh
source env.sh
dotnet build bench/connection_ceiling/csharp -c Release
python -m bench.connection_ceiling.idle --trials 3 > /tmp/idle.csv
python -m bench.connection_ceiling.check_batch
dotnet run --project tests/library/activation/csharp -c Release -- --check
```

The [batch control](check_batch.py) builds two temporary copies. With one active request and 511 eligible peers, the original retired 32. Changing only the cap to 64 let the one-eighth rule retire 63. The control requires that specific failure. The 128-slot default cannot distinguish the two caps.

The loopback driver uses Linux process counters and requires at least 10,512 file descriptors per process. It raises its own soft limit when the hard limit permits. Use `--connections 128` for a small functional check.
