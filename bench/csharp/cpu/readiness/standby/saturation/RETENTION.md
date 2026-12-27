[Workload](README.md) / [C# memory investigation](https://github.com/davidfowl/wirelab/issues/296)

# What stays resident after the connections close?

**The benchmark was allocating memory between rounds.** Moving thread
and working set sampling out of the server removed 15.77 MiB of managed
allocations over 260 snapshots. The server still held 60.48 MiB of
proportional resident memory after shutdown and two full collections,
with a managed estimate of 0.59 MiB. Counting managed objects alone
cannot tell us how much physical memory a running instance needs.

## Separate the measuring code from the workload

Each row is one Linux process with the same 32 eager application workers
and listener across four waves of the [64-round schedule](README.md#repeat-the-schedule).
Each wave starts with 49 new connections. After the last replies the
driver checks EOF and closes every socket. The host samples memory,
waits two seconds and samples again. Only the middle run explicitly
requests collections between waves.

| Capture in order | Snapshot bytes | In-round allocated bytes | Allocated bytes from listening to disposal | CPU µs/exchange by wave |
|---|---:|---:|---:|---|
| [Natural](natural.json.xz) | 16,550,832 | 59,763,808 | 80,244,840 | 641 / 307 / 286 / 304 |
| [Forced](forced.json.xz) | 16,622,952 | 59,619,576 | 80,457,192 | 489 / 310 / 240 / 219 |
| [External](external.json.xz) | 13,200 | 59,900,504 | 63,775,152 | 415 / 196 / 384 / 306 |

The first two runs used `9641d1f7`. In the [host](../Host/Saturation.cs)
the calling thread counts its own allocation while refreshing process
data, reading working set and thread count, and printing the result.
External (`1ff96161`) prints only the worker count. The [driver](retention.py)
reads RSS and thread count from Linux instead. All runs read PSS from
`smaps_rollup`. The change moves work into the driver. Its cost is
outside the server process totals.

Each wave has 18,496 measured exchanges plus 49 warmups. CPU and
in-round allocations include application and control work during those
rounds. The lifetime delta also covers warmup, snapshots, other work
between rounds and shutdown. These are cumulative allocated bytes.
They count objects even if the GC has already reclaimed them.

## What can a collection explain?

PSS gives each process a proportional share of resident shared pages.
All values below are MiB. Each quiet sample precedes any requested
collection. After wave four the host checks the listener drained with
74,180 completed exchanges and no other outcomes, disposes the listener
and workers, then requests two blocking full collections around a wait
for pending finalizers. This last diagnostic runs in **all three** modes.

| Capture | Listening | Quiet 1 | Quiet 2 | Quiet 3 | Quiet 4 | Drained | Disposed | Collected |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Natural | 29.83 | 58.61 | 57.65 | 60.66 | 63.83 | 64.58 | 64.24 | 61.75 |
| Forced | 29.80 | 49.61 | 60.41 | 60.42 | 60.69 | 53.92 | 53.59 | 53.29 |
| External | 28.98 | 56.80 | 55.65 | 58.39 | 61.35 | 62.37 | 61.96 | 60.48 |

The forced run lets us compare two observations within one process
while the listener and all workers are still available.

| Wave | Managed before → after GC | PSS before → after GC |
|---|---:|---:|
| 1 | 3.64 → 0.95 | 49.61 → 49.89 |
| 2 | 13.04 → 0.93 | 60.41 → 60.41 |
| 3 | 11.07 → 0.93 | 60.42 → 60.42 |
| 4 | 9.58 → 0.96 | 60.69 → 53.05 |

After disposal and collection the external run had 28.05 MiB anonymous
PSS, 26.14 file-backed and 6.30 shared memory. These kernel categories
overlap with the runtime's accounting. Adding managed bytes to them
would double count memory. Separate attribution to stacks, pools,
native code and runtime structures remains open.

The [runtime sample](../Host/Retention.cs) uses `GetTotalMemory(false)`,
which can include unreachable objects. Committed, heap and fragmented
bytes describe the last completed GC. JIT IL bytes count input to the
compiler. They give no native code size. The process and kernel readings
are sequential while the driver and host wait for one another. Runtime
threads can still run. Four waves establish neither a plateau nor a leak.
Keep forced collections out of the server.

## Did replies still arrive on time?

All 222,540 exchanges across the three processes completed, including
the expected 503s. Each row covers 65,536 scheduled probes. A miss means
the client had not verified the reply by the end of its batch's 500 ms
window. The last scheduled probe had only 1.953125 ms left. The p99
runs from each individual scheduled time to verification.

| Capture | p99 ms | Misses | Behind prior reply | Eligible but unsent | Sent, awaiting verification |
|---|---:|---:|---:|---:|---:|
| Natural | 23.336 | 120 | 35 | 24 | 61 |
| Forced | 11.075 | 63 | 0 | 11 | 52 |
| External | 21.240 | 78 | 5 | 25 | 48 |

The last column includes client, socket and server time. Single runs in
fixed order on a shared host cannot establish a latency or CPU win.
Repeat with paired controls before changing defaults. The separate
[1,000-connection comparison](../../../../../scale/README.md) uses a
different workload. These runs do not close that memory target.

## Reproduce

From the repository root, replay the archives first. The Python checks
cover counter ordering, allocation budgets, collections and timing.
[Lean](../../mixed/Backlog.lean) independently recomputes the schedule,
per-connection ordering and deadline buckets from timestamps. It trusts
the driver's timestamps and HTTP checks and makes no GC claim.

```sh
source env.sh
d=bench/csharp/cpu/readiness/standby
m=bench.csharp.cpu.readiness.standby.saturation
python -m unittest "$m.test_memory" "$m.test_report"
for mode in natural forced external; do
  file="$d/saturation/$mode.json.xz"
  python -m "$m.memory" "$file"
  python -m "$m.memory" "$file" --trace |
    lean -DwarningAsError=true --run "$d/../mixed/Backlog.lean" saturation
done
```

For a fresh capture allow about eight minutes. The recorded runs used
Linux with a shared four-CPU quota, client CPUs 0–1, server CPUs 2–3,
Python 3.12.14, .NET SDK 11.0.101, runtime 11.0.1 and server GC.
The current host supports all three modes.

```sh
work=$(mktemp -d)
mkdir -p ../scratch/wire
dotnet build "$d/Host" -c Release --disable-build-servers -o "$work/out"
for mode in natural forced external; do
  flock ../scratch/wire/timing.lock taskset -c 0,1 \
    unshare --user --map-root-user --net python tools/netns.py \
    python -m "$m.retention" "$work/out/Standby.dll" "$mode" > "$work/$mode.json"
  python -m "$m.memory" "$work/$mode.json"
done
```
