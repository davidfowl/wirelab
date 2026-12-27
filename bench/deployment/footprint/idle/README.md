# What is suspended during a zero-byte read?

[Memory target #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Linux .NET 11 store at 457facb3](https://github.com/davidfowl/wirelab/tree/457facb3/comparison/boundary/csharp) ·
[Heap captures](heap.jsonl) · [Timed trials](timing.jsonl)

**Keep the current listener.** Removing a compiler-generated object saved
32 KiB across 1,024 slots. With 1,000 open connections the experimental
server used more process memory than both controls in five of six rounds.
It never used less than both. The cause remains open.

## What stays alive after the buffers return?

All four 1,000-client captures had 1,000 distinct sockets waiting for an
empty read, zero nonempty input, split-line or response arrays on Wire,
and nine or ten 8 KiB arrays in the shared pool. Each process had 1,024
slots and 24 pending accepts. Here is every nonfree object in the first
**stock** heap walk, grouped by shallow size including object headers.

| Group | Bytes |
|---|---:|
| Runtime async continuations | 955,912 |
| Cancellation sources, callbacks, registrations and timers | 496,096 |
| Sockets, handles, contexts and addresses | 409,960 |
| Watched streams and their two sides | 336,000 |
| Wire | 240,000 |
| Runtime async tasks and value task source helpers | 147,528 |
| All byte arrays, including pooled buffers | 82,441 |
| Idle slots | 73,728 |
| Slot closures | 40,960 |
| Accept operations and socket event arguments | 9,800 |
| Other objects | 314,080 |
| **Total** | **3,106,505** |

**Runtime async is on.** The [decoder](../../heap/Reader/Continuations.cs)
resolved the same chain 1,000 times in each large capture. Fill (104 B)
points to Session (448), then RunSessionAsync (112), Serve (160) and
ConnectionSlot. That is 824 B per connected peer before the slot. The
listener keeps 1,024 ConnectionSlot frames even with no clients. See the
[earlier measurements](../../heap/sustained/parked/live/methods/).

The [reader](Idle.cs) joins Wire to a distinct slot, peer and stream,
checks the waiting reader has no destination storage and checks the
writer is not waiting. Counting wrapper objects alone failed our first
replay. After the readiness exchange, each empty listener had three
stream objects but zero Wires, established sockets or named Fill frames.
The replay allows this residual only at startup. The count of accept
operations also differs from the queue length. The first stock walk
found 25 pairs, of which 24 were [linked to the queue](../accepts/).

## Can the caller pass the slot directly?

The [experimental patch](args.patch) passes the index and slot to the
local Serve method. It leaves the order of admission, release, shutdown
and disposal alone. The compiler drops the 40-byte closure and enlarges
the suspended ConnectionSlot from 128 to 136 bytes. The net reduction
is 32 bytes per configured slot at rest and with 1,000 peers. At four
peers one trial also grew Serve from 216 to 240 bytes per peer. We
observed different frame sizes across workloads and did not infer
method identity from size.

| Peers | Named frames + closures saved, B | GC estimate saved, B | All walked objects saved, B |
|---:|---:|---:|---:|
| 0 | 32,768 / 32,768 | 32,768 / 32,888 | 32,436 / 32,888 |
| 4 | 32,768 / 32,672 | 50,024 / 31,600 | 50,076 / 40,450 |
| 1,000 | 32,768 / 32,768 | 38,384 / 25,984 | 38,592 / 25,742 |

Each pair gives forward and reverse order, subtracting candidate from
stock. All entries are fresh processes. The [diagnostic host](../counters.patch)
forces two full collections before sampling GC.GetTotalMemory(false).
The dump comes later and can include unreachable objects. These are
separate observations. Neither is a root analysis. Before those collections
the 1,000-peer processes had allocated 84.6–85.1 MB since startup,
including warm-up. That total says little about what stays alive.
The exact generated closure name, state values and private runtime
fields are specific to these builds. Unknown types remain in Other.

## Does process memory fall under traffic?

The counter-free [store comparison](../accepts/timing.py) uses all six
orders of stock, candidate and a second launch of the same stock binary.
These are medians in that order. The driver keeps four requests in
flight and samples Linux proportional set size (PSS) after the timed
work while the sockets remain connected. Each GET verifies three bytes.

| Workload | Server CPU µs/GET | PSS MiB | p99 µs | GET/s |
|---|---:|---:|---:|---:|
| 4 open | 19.31 / 19.92 / 20.12 | 64.59 / 63.11 / 63.50 | 278 / 265 / 298 | 74,277 / 77,808 / 66,272 |
| 1,000 open | 11.78 / 11.33 / 13.03 | 76.24 / 87.62 / 76.76 | 230 / 184 / 252 | 67,638 / 71,484 / 63,113 |
| New socket per GET | 142.54 / 150.86 / 174.41 | 58.57 / 58.25 / 58.31 | 1,299 / 2,015 / 2,153 | 9,794 / 9,234 / 8,131 |

All 1,512,000 timed GETs passed across 54 launches. At 1,000 open there
were zero timed reconnects. CPU ranged from 15.3% below to 16.6% above
the mean of the paired stock launches. PSS was above that mean in all
six rounds. The separate diagnostic PSS differences changed sign.
These observations cannot explain which pages grew in the ordinary
process. Sample its mappings before adding any diagnostics in the next
comparison. No speed claim, sustained-load result or Native AOT inference.

## Reproduce

Linux x64, four shared CPUs, server GC, SDK 11.0.101, runtime 11.0.1,
Go 1.27.5, GNU readelf and the matching DAC. Run one experiment at a
time. Use a private directory on a machine where the local store can
be inspected. The build compares the host libraries byte for byte.
The reader uses temporary dumps and publishes only aggregate counts.
The 16-handler [progress check](progress.sh) covers reuse, refill,
handover and spare-slot stop. Its four-slot control timed out at four
handlers on both builds as expected.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=4
ulimit -c 0
work=$(mktemp -d)
dir=bench/deployment/footprint/idle
m=bench.deployment.footprint.idle
bash "$dir/build.sh" "$work"
taskset -c 0-3 python -B -m "$m.capture" "$work" timing
taskset -c 0-3 python -B -m "$m.capture" "$work" heap
taskset -c 0-3 bash "$dir/progress.sh" "$work"
python -B -m "$m.report" "$work"
```

Replay the archived counts, pairings and altered-record controls offline.

```sh
python -B -m bench.deployment.footprint.idle.report
python -B -m unittest bench.deployment.footprint.idle.test_idle
```
