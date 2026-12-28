[Benchmarks](../README.md) / [Connection progress](../../spec/CONNECTIONS.md#when-can-a-listener-reuse-a-slot)

# Can two clients keep working when six others stop reading?

**Yes, for the duration of this experiment.** C#, Blood, native Rattle and Kestrel each returned the expected bytes on two request streams while six other connections had queued output. Across both runs we checked 131,072 scheduled GETs including controls. After every measured interval we checked eight simultaneous replacement connections. Each answered twice and the server socket count returned to its initial value.

The six paused readers occupied six of eight workers in Blood and Rattle. C# had a limit of 128 connections. Kestrel used its comparison configuration. This measures equal workloads at different fractions of capacity. The separate [portable profile](../../conformance#output-pressure-adapter) fills every slot in the three project servers.

## What did it cost?

All times after RSS are milliseconds. Each value is the median across four trials. The latency columns use each trial's 99th percentile, calculated separately for the two streams. The column numbers are GETs per connection.

* **Lag** measures time from the scheduled instant to when the driver started work. It includes waiting for the preceding reply on that stream.
* **Due** measures time from the same instant until the driver verified the reply, including connection setup or EOF where applicable. Subtracting percentiles does not give the service percentile. The CSV records that separately.
* **Idle** starts just before closing the paused peers and leaving the driver pool. It ends at the first observation of the initial server socket count. **Refill** starts at that same instant and includes eight replacement connections, two verified replies each, EOFs and another return to the initial count.

### Driver and server sharing CPUs 1–4

| Server | Paused | CPU µs/GET | RSS MiB | Lag 64 | Due 64 | Lag 4 | Due 4 | Idle | Refill |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| C# | 0 | 391.3 | 62.0 | 35.74 | 37.53 | 41.78 | 43.73 | 3.10 | 11.99 |
| C# | 6 | 384.3 | 62.8 | 5.20 | 7.10 | 10.12 | 11.72 | 7.46 | 20.23 |
| Blood | 0 | 119.1 | 5.8 | 15.36 | 16.35 | 17.00 | 18.95 | 2.47 | 13.50 |
| Blood | 6 | 99.4 | 6.3 | 8.46 | 10.42 | 8.05 | 9.62 | 3.73 | 7.82 |
| Rattle | 0 | 112.2 | 4.9 | 41.46 | 43.41 | 49.58 | 51.53 | 3.37 | 10.35 |
| Rattle | 6 | 127.9 | 4.9 | 32.77 | 34.72 | 34.84 | 36.74 | 4.84 | 10.56 |
| Kestrel | 0 | 389.7 | 91.0 | 44.72 | 46.67 | 42.78 | 44.65 | 15.26 | 32.35 |
| Kestrel | 6 | 479.6 | 91.0 | 22.10 | 24.05 | 36.00 | 37.44 | 12.75 | 29.37 |

### Driver on CPU 0 and server on CPUs 1–4

| Server | Paused | CPU µs/GET | RSS MiB | Lag 64 | Due 64 | Lag 4 | Due 4 | Idle | Refill |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| C# | 0 | 476.6 | 63.6 | 32.22 | 34.09 | 34.18 | 35.75 | 6.70 | 19.41 |
| C# | 6 | 495.5 | 62.7 | 23.95 | 25.90 | 27.34 | 29.28 | 6.99 | 28.03 |
| Blood | 0 | 164.9 | 5.9 | 64.29 | 66.24 | 73.48 | 75.43 | 7.11 | 23.33 |
| Blood | 6 | 166.7 | 6.1 | 29.09 | 31.04 | 30.05 | 32.00 | 6.35 | 13.05 |
| Rattle | 0 | 87.2 | 4.9 | 60.72 | 62.40 | 79.42 | 81.38 | 3.87 | 11.19 |
| Rattle | 6 | 101.0 | 4.9 | 25.33 | 26.89 | 24.20 | 25.72 | 4.19 | 12.27 |
| Kestrel | 0 | 400.3 | 90.9 | 89.84 | 91.79 | 95.02 | 96.98 | 8.40 | 24.88 |
| Kestrel | 6 | 525.1 | 91.0 | 21.52 | 23.44 | 23.42 | 24.93 | 3.96 | 12.02 |

### Why did all four look faster with stalled readers?

Every server had lower median scheduled p99 under pressure in both runs. The driver's start lag also fell in every comparison. In the second run, for example, the Blood stream with four GETs per connection went from 75.43 to 32.00 ms, while its lag fell from 73.48 to 30.05 ms. The numbers cannot distinguish scheduler delays, the wait behind an earlier request and changes in server behavior. CPU affinity alone did not remove the variation. We cannot conclude that adding slow readers improved latency.

The C# store used less median CPU per GET than Kestrel with six stalled readers in both runs. With no stalled readers the ordering reversed between runs. RSS includes the runtime and application. It grew across the run, especially during initial trials. The C# process in the first run went from 41,624 KiB after the first timed interval to 70,812 KiB after the final refill. These samples cannot separate runtime warmup from retained allocations. There is no steady-state memory bound here.

## What is held constant?

1. Start one [store](../../comparison/boundary) per server and reuse it for four pairs, alternating which arm goes first. Use the same server order in both files. Seed a 512 KiB value and a three-byte marker. Warm with 256 marker GETs and an eight-connection refill.
2. Pause zero or six clients. Each sends 16 pairs of large and marker GETs, requests a 16 KiB receive buffer and stops consuming after the first head and one body byte. Wait 100 ms. Sample each server-side TCP send queue by both endpoints before and after timing. The minimum across all pressure samples was 3,555,328 bytes per connection. These kernel queues are outside RSS. Two samples cannot establish continuous blockage.
3. Schedule 1,024 marker GETs per second in aggregate for two seconds. Each stream handles one request at a time. A late stream catches up against its original clock without skipping requests. This caps concurrency at two active probes and cannot model unrestricted arrivals.
4. Measure all server threads with the process CPU clock during the probe interval. This excludes setup and refill but can include work on stalled connections. Sample RSS from Linux smaps_rollup before release and after refill. The two-second socket-count timeout applies separately at each return to idle. The driver polls at 5 ms intervals if the count differs. A count alone cannot identify which descriptors survived.
5. Keep all eight replacements open until each has replied once. Verify all second replies and EOFs. The [runner](run.py) rejects inconsistent counts, missing queued bytes or an incorrect response. For ordered resumption of stalled output see the [single-reader comparison](../PRESSURE.md).

## Reproduce on Linux

Build the [three stores](../../comparison/boundary#reproduce-the-run) and Kestrel on .NET 11. The measurements used [3e2101c](https://github.com/davidfowl/wirelab/commit/3e2101c), .NET runtime 11.0.1, native Rattle with cached dependencies and a shared machine with a four-CPU quota. The driver verifies that the Rattle store matches its verdict. Adapt the CPU lists to your host. Omit both occurrences of the Kestrel flag for just the three libraries.

```sh
source env.sh
dotnet build comparison/boundary/kestrel -c Release
out=$(mktemp -d)
taskset -c 1-4 python -m bench.occupancy.run --kestrel > "$out/results.csv"
taskset -c 0 python -m bench.occupancy.run --server-cpus 1-4 --kestrel > "$out/separate.csv"
python -m bench.occupancy.report "$out/results.csv"
python -m bench.occupancy.report "$out/separate.csv"
python -m unittest bench.occupancy.test_report
```

The [first recording](results.csv) and [repeat](separate.csv) include every trial. Run the [report](report.py) on either file to check the rotation, workload counts, timing relationships, queue observations and socket counts.

## What memory remains after refill?

Six readers stopped after receiving the first response head and one byte.
**All four servers had about 22 MiB of payload queued in TCP.** That
quantity would be invisible in a chart of process memory alone. The
[original run with retention measurements](retention.csv) and an
[independent repeat](repeat.csv) used fresh server processes on the
same Linux host. Together they checked 131,072 scheduled GETs and 64
refills. Each refill held eight replacement connections open together
and verified two replies per connection.

### How much more did the process hold than during ordinary traffic?

Each cell gives the first run and repeat, in that order. The queue
column totals the six server send queues just before release. The next
three columns measure **extra process PSS** relative to the paired run
without stalled readers. PSS counts private pages in full and apportions
shared pages among the processes mapping them.

| Server | Queued MiB | Before release KiB | After refill KiB | After 500 ms quiet KiB |
| --- | ---: | ---: | ---: | ---: |
| C# .NET 11 | 21.76 / 21.76 | +1,096 / +1,401 | +1,108 / +1,431 | +148 / −346 |
| Blood | 21.73 / 21.73 | +2,578 / +2,820 | +1,050 / +1,800 | +1,050 / +1,800 |
| Native Rattle | 21.84 / 21.84 | +12 / +10 | +12 / +10 | +12 / +10 |
| Kestrel | 21.75 / 21.74 | +1,787 / +2,433 | +1,883 / +2,433 | +373 / +1,820 |

For each phase subtract that arm's own starting PSS, then subtract the
control's change from the pressure arm's change. Report the median of
the four paired differences. The process lives across all four pairs.
The order alternates to expose warmup and reuse effects. For example,
C# quiet differences in the repeat were −5,234, +324, +6,524 and
−1,016 KiB. The negative median means the control grew more in that
comparison. It gives no evidence that stopping readers saves memory.

### How big was each process?

These are absolute median PSS values for the six-reader arms, in MiB.
The starting samples include earlier work in the same process. The
difference between two medians generally differs from the paired
statistic above.

| Server | Starting | Before release | After refill | After 500 ms quiet |
| --- | ---: | ---: | ---: | ---: |
| C# .NET 11 | 56.46 / 51.01 | 56.58 / 53.76 | 56.62 / 53.85 | 56.62 / 53.88 |
| Blood | 4.59 / 4.57 | 7.11 / 7.33 | 7.11 / 7.32 | 7.11 / 7.32 |
| Native Rattle | 2.37 / 2.37 | 2.38 / 2.38 | 2.38 / 2.38 | 2.38 / 2.38 |
| Kestrel | 82.15 / 82.14 | 84.31 / 84.41 | 84.39 / 84.41 | 84.41 / 84.42 |

The stores serve the same value by reference in [Blood](../../comparison/boundary/blood/main.blood),
[C#](../../comparison/boundary/csharp/Program.cs) and [Rattle](../../src/rattle/examples/store.rs).
That decision alone cannot predict resident memory. For example, Blood
still grew by 5,260 and 6,752 KiB from the first baseline to the last
quiet sample across both arms. The snapshots cannot identify live
objects, allocator capacity or which component kept those pages.

### What establishes recovery?

The [recorder](retention.py) matches each paused IPv4 connection by
both endpoints to a server-owned socket inode. It requires queued output
on the same sockets on both sides of the scheduled work. It reads
`Pss` and `Pss_Anon` together from `smaps_rollup` outside the timed
GET and refill intervals. The extra sampling delays closing the paused
peers. Closing them abandons their responses. The [resumption check](../../tests/server/writer_pressure/)
covers a different behavior.

After refill the original paused inodes must be absent from the process,
even if its socket count already matches the baseline. A further sample
follows at least 500 ms without driver requests. [Vigil](../../spec/vigil/occupancy_memory.vigil)
judges the recorded order of observations, including each replacement's
two replies. Its ticks are ordinal. Python checks the bytes, time
intervals and counters. Neither establishes continuous blockage or
simultaneous handler execution.

Linux exposed outstanding TCP bytes through `/proc/net/tcp` but omitted
per-socket allocation counters from `ss -m` here. Queue bytes exclude
kernel bookkeeping. Closed sockets may outlive their descriptors.
Keep process and queue figures separate. Peak usage, steady-state
retention and deployment budgets remain open in [#4](https://github.com/davidfowl/wirelab/issues/4).

### Reproduce the retention runs

The store sources were at `5afb56ee`. We used Linux 6.18.64, a four-CPU
quota, .NET SDK 11.0.101, runtime 11.0.1 and Blood 0.0.19. The native
Rattle store from `3e615d49` matched its verdict byte for byte. Its
sources were unchanged. Both launches reused the same binaries.
Build the stores as above, then run from the repository root.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=4
out=$(mktemp -d)
scripts/ci/vigil.sh
python -B -m unittest bench.occupancy.test_report
for name in retention repeat; do
  taskset -c 0 python -B -m bench.occupancy.run --kestrel --retention --server-cpus 1-4 > "$out/$name.csv"
  python -B -m bench.occupancy.report --trace "$out/$name.trace" "$out/$name.csv"
  vigil/bin/vigil judge spec/vigil/occupancy_memory.vigil "$out/$name.trace" --unit ms
done
```
