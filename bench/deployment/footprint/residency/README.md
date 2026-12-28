# What stays resident after the last client leaves?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Eight launches](trials.jsonl) · [Replay](report.py)

**The extra memory survived seven seconds without a client.** After
seven groups of 1,000 connections, ordinary .NET 11 Native AOT processes
still occupied 39–41 MiB. In separate diagnostic processes, two full
collections after drain took about 40 MiB down to 7 MiB. The managed
estimate then stood at 1.6 MiB. The cost of retaining resident pages is
real even after active requests and connections are gone.

The [earlier experiment](../first_fill/writer/reconnect/) collected
while peers were still present, before inspecting the empty server.
This time we let clients finish their last GET and close. The first
forced collection comes only after our last unassisted reading.
Ordinary servers never receive a collection command. The pauses are
minimums. Checking sockets, reading counters and accounting for the
completed waves take additional time.

```text
1,000 clients → final paced wave → wait 2 s → verify 1,000 more replies
             → close all clients → wait 2 s → measure → wait 5 s → measure
                                                                ↓ probes only
                                                  collect twice → measure
```

In the [paired GC budget experiment](limit/) the same ordinary binary
used 67.35% less paired end PSS under heavy turnover. The scheduled
p99 cost on persistent clients and the scope of the small GET workload
matter before choosing a budget.
A [separate diagnostic run](pauses/) checks when GC suspensions
coincide with missed deadlines.
The [next experiment](progress/) counts how many requests had reached
the application at each deadline.
The [reply trial](reply/) follows each GET through the server socket
and the client status-line read.

## Ordinary processes

Each row is one listener, with 1,024 slots. Each served 98,000 GETs of
the same 1 KiB value. A seven-group launch replaced all clients six
times. That changes how many requests belong to setup and final checks.
Throughput and CPU comparisons belong to the separate paired trial.

| Launch order | Groups | Idle KiB | Quiet with peers KiB | Empty at 2 s KiB | Empty at 7 s KiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| First | 1 | 4,620 | 15,712 | 16,240 | 16,240 |
| First | 7 | 4,644 | 42,288 | 42,292 | 42,292 |
| Reverse | 7 | 4,772 | 40,264 | 40,268 | 40,268 |
| Reverse | 1 | 4,652 | 16,824 | 16,832 | 16,832 |

Linux proportional set size (PSS) divides shared pages among their
mappers. It excludes kernel socket buffers. On the seven-group launches
the main heap and mappings shaped like glibc arenas together occupied
792 and 812 KiB at seven seconds. Other anonymous or unassigned
mappings accounted for 38,996 and 36,832 KiB. That row can include GC
regions, thread stacks and additional native memory. We cannot assign
its entire value to managed objects.

The [classifier](maps.py) uses the [existing arena heuristic](../ledger/maps.py).
Each mapping walk immediately follows its rollup. Individual mappings
round down to KiB, and pages can change between reads. The replay
checks the partition and flags differences above 1 MiB. No process
addresses, paths or heap dumps are needed to replay the readings.

## What can the collector release?

These four launches used the [diagnostic copy](../counters.patch).
All columns are KiB except the generation counts. The first PSS is
at seven seconds after drain. The second follows two aggressive
collections with a finalizer wait between them.

| Order | Groups | PSS before → after | Gen 0 / 1 / 2 before | Committed at last GC before → after | Managed estimate after |
| --- | ---: | ---: | --- | ---: | ---: |
| First | 1 | 16,204 → 8,112 | 6 / 1 / 0 | 11,648 → 3,764 | 1,641 |
| First | 7 | 40,778 → 7,018 | 5 / 1 / 0 | 36,664 → 2,236 | 1,675 |
| Reverse | 7 | 40,796 → 7,340 | 5 / 1 / 0 | 36,664 → 2,512 | 1,672 |
| Reverse | 1 | 15,948 → 9,932 | 6 / 1 / 0 | 11,712 → 5,516 | 1,649 |

Committed memory describes the **last collection**. The process may
have allocated more since then. PSS, committed pages and live objects
overlap. Adding them together would count some bytes twice. The
observed drop after collection makes GC policy worth measuring. It does
not justify forcing collections in an HTTP library or establish a leak.

All 784,000 GETs passed. Lean agreed with the Python checker on all
720 wave decisions. There were no throttled periods during the group
windows. Two launch orders show a repeatable observation on this
host. They cannot establish a general memory or latency guarantee.

## Reproduce

Use Linux x64, .NET SDK 11.0.101 with runtime 11.0.1, Go, Lean and the
repository environment. The [pinned source](https://github.com/davidfowl/wirelab/tree/90329ad4/src/csharp)
matches the shipping C# sources at 9cab7251. We reused the stock server,
client and probe from the [shared-wait build](../idle/retry/common/).
The candidate from that experiment never runs here.

```bash
set -eu
source env.sh
d=bench/deployment/footprint
m=bench.deployment.footprint.residency
python -B -m "$m.report"
python -B -m unittest "$m.test_maps" "$m.test_report"

# Fresh run on an otherwise idle machine
umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
pair=$(mktemp -d)
out=$(mktemp -d)
bash "$d/idle/retry/build.sh" "$pair" common
python tools/netns.py taskset -c 0-3 python -B -m "$m.run" "$pair" "$out"
python -B -m "$m.report" "$out" "$pair"
```

Reserve CPUs 0–3 for the server and CPU 4 for the driver. Here network
namespace creation was denied. We ran without the namespace wrapper
using exclusive loopback port 28739. Passing the build directory to
the report verifies all four artifact hashes.
