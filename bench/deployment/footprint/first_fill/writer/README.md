# Can a smaller response buffer offset the CPU cost of the first read?

[Memory goal #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Timed servers](trials.jsonl) · [Allocation probes](probe.jsonl) ·
[Original decision rule](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8136021073)

**The combined build passed the paired CPU and memory checks for this
workload.** It allocated about 25% fewer bytes per GET. With 1,000
senders, scheduled p99 rose 3.46% and end memory remained well above
nginx. Keep this an experiment until we understand the latency result,
larger responses and memory after repeated groups of connections.

| Senders on 1,000 sockets | Server CPU per GET | End PSS | Below both controls on PSS | Scheduled p99 |
| ---: | ---: | ---: | ---: | ---: |
| 4 | −7.88% | −5.76% | 6/6 | −24.68% |
| 1,000 | −3.54% | −7.61% | 6/6 | +3.46% |

All **4,608,000 timed GETs** returned the expected three bytes.
The separate allocation probes checked another 768,000 GETs.
Stock allocated 410.21–412.37 bytes per GET across those probes,
the candidate 305.79–306.92. These are process-wide allocation
deltas. They include background work and do not measure retained bytes.

## Where the time went

Medians of six launches. Scheduled p99 starts at the intended release,
including any delay before the driver starts the wave. Exchange p99
starts at the individual request write. The percentiles can describe
different requests. The offered rate was fixed near 20,000 GET/s, so
throughput here does not measure maximum capacity.

| Senders | Build | Idle → end MiB PSS | Server / client µs per GET | GET/s | Exchange / scheduled p99 ms | Late waves of 576 |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 4 | Stock | 4.61 → 15.11 | 11.76 / 13.10 | 20,157 | 0.28 / 27.06 | 4 |
| 4 | Combined | 4.54 → 14.21 | 10.52 / 12.23 | 20,154 | 0.23 / 20.34 | 1 |
| 4 | Repeat | 4.56 → 15.09 | 11.02 / 12.80 | 20,153 | 0.27 / 28.05 | 4 |
| 4 | nginx | 8.12 → 8.71 | 18.95 / 18.73 | 20,127 | 0.35 / 34.94 | 8 |
| 1,000 | Stock | 4.61 → 15.15 | 10.99 / 14.81 | 20,148 | 15.01 / 32.47 | 4 |
| 1,000 | Combined | 4.60 → 14.34 | 11.11 / 15.68 | 20,144 | 15.26 / 33.23 | 3 |
| 1,000 | Repeat | 4.57 → 15.23 | 11.42 / 16.33 | 20,145 | 18.48 / 38.03 | 4 |
| 1,000 | nginx | 8.13 → 8.73 | 20.53 / 20.93 | 20,122 | 23.07 / 42.44 | 12 |

A wave was late if its last reply missed the next 50 ms target.
All three late waves on the 1,000-sender candidate occurred in round
two. Its scheduled p99 reached **99.66 ms** against 47.78 and 40.79 ms
for stock. Time to start a write reached 52.79 ms at p99. Exchange
p99 was 15.18 ms, below both controls. The client contributed delay,
but these summaries cannot assign the cause of the slowest replies.

The candidate spent less CPU than both controls in five rounds at
four senders and four rounds at 1,000. Even the two stock launches
differed by up to 14.63% and 10.34% of their mean respectively.
No ordinary run recorded cgroup throttling. Repeat on another host
before generalizing the CPU result. The [previous repeated groups](../paced/retained/)
show why a single group can also understate process memory.

## Two costs on a quiet connection

Between requests C# waits for a zero-byte read. If that wait suspends,
it releases the arrays and clears them on return. There are two costs
on the three-byte reply path.

* **Waiting.** The [earlier experiment](../) moved the first read
  into the session loop, saving a continuation. It missed the
  [paced CPU target](../paced/) by 1.43% at four senders.
* **Writing.** The next response rents at least 8 KiB. For a small
  reply most of that array will only be touched to clear it. The
  [smaller writer](../../../../csharp/idle_buffers/capacity/) requests
  256 bytes initially. The pool may return more.

The [combined edit](edit.py) tries both in an extracted copy of
[e97c1911](https://github.com/davidfowl/wirelab/tree/e97c19116c06a5eaff883df6c3e7c0f90c47b65a).
It keeps the full 8 KiB input window. A previous [smaller reader](../../../heap/sustained/buckets/)
needed an extra split buffer and a refill for a 1 KiB field.
There is no new timer, admission rule or change to the shipping library.

## Where a smaller writer can lose

With an 80-byte head in a 256-byte array, only 176 bytes remain.
The original writer could combine a 1 KiB body with this head.
The candidate still chooses to combine them. It then grows the array,
copies the head and returns the first array. A reply just over the
original limit still uses the separate path. A transport can send
two slices together, so these decisions do not count system calls.

The timed GET never forces growth. It measures the combined edit
against stock. It cannot tell us the writer's incremental CPU cost
or predict performance on larger responses.

## How we compared the builds

Each launch opened 1,000 persistent connections, warmed all of them
and sent 96 waves of 1,000 GETs. The Go client targeted a new wave
every 50 ms. Four senders handled 250 connections each, or 1,000
senders handled one each. A final GET on every original socket checked
reuse after the memory sample. We timed the server and client separately.
The host used CPUs 0–3 and the driver used CPU 4 on an AMD EPYC 9V74
with a shared four-CPU quota. This was loopback traffic.

Both C# builds used .NET 11 Native AOT and server GC. Each round
started stock twice from the same executable and the candidate once.
All six orders ran per sender count. Four-worker nginx served the same
three bytes from a file, including its master and workers in the cost.
It ran before or after the trio. That comparison is descriptive.

We took the median of six within-round ratios, dividing the candidate
by the mean of the two stock readings each time. The CPU target is a
ratio at most one at **both** sender counts. End PSS must beat **both**
controls in every round. A low median alone cannot pass this check.
PSS is proportional resident memory at a point in time. It excludes
kernel socket storage and does not identify live managed objects.

## What we checked

* Both ordinary native executables passed the existing suffix,
  pipelining, 100 Continue, link, replacement, length and 16 store
  history checks. These ran against the same binaries as the timed trials.
* The [managed checks](check.py) ran 20 response placement cases on
  each JIT library, covering fresh and reused requests, generated and
  buffered content, exact fit and one byte over. Removing the placement
  adjustment produced two writes where one was expected. Both libraries
  also passed 13 read schedules and 49 requests through the concurrency
  and handover test. The missing refill and four-slot controls failed.
* Separate tracked builds on the default and portable transports
  returned all three leases after a split request and both after the
  following GET. Both detected the omitted clear request. The tracker
  itself always clears arrays.
* [Capacity.lean](../../../../csharp/idle_buffers/capacity/Capacity.lean)
  checks the placement arithmetic for valid counts and capacities up
  to 8 KiB. It does not check the caller, array pool, copies or I/O.

* The [native replay](native.py) checked 535 EOF cases per timed
  executable, including pipelined and sequential histories. The
  [compiled comparison](../checked/) passed on these two libraries.
  Lean checked the shared temporary across 1,204 instructions plus
  EOFIL, HeadEOF and HeadPaths. All ten comparison tests passed.
  This covers the first read. The response growth calculation remains
  outside that compiled comparison.

[Checking the compiler inputs](inputs.py) matched each managed DLL to
the path in the retained ILC arguments. The ordinary Store executable
and detached symbols had matching build IDs. The original measurement
used [this build script](https://github.com/davidfowl/wirelab/blob/f5a476d2/bench/deployment/footprint/first_fill/writer/build.sh).
The counter publish reused the build directory before we inspected
the arguments. We assume the library stayed unchanged between publishes.
The script now checks immediately after the ordinary publish. The
compiler, runtime and [IL comparison assumptions](../checked/#what-remains-trusted)
remain trusted.

Lean agreed with all 5,376 wave decisions and the paired gates.
Codex reviewer `admission_gap_reviewer` independently checked the eight
artifact hashes, the 56 records and the paired figures on these same
records. Neither check reproduces the traffic on another machine.

## Reproduce

Use Linux x64, .NET SDK 11.0.101, runtime 11.0.1, Go 1.27.5, Lean 4.19.0
and nginx 1.31.12. Keep the source commit above and the original paced
client source at caf0ee68 available. From the repository root the
[existing report](../paced/report.py) checks both manifests, request
counts, per-wave timing and decisions against Lean.

```bash
source env.sh
d=bench/deployment/footprint/first_fill
m=bench.deployment.footprint.first_fill
python -B -m "$m.paced.report" "$d/writer"
python -B -m unittest "$m.test_report" "$m.paced.test_report" "$m.paced.test_clocks"
lean -DwarningAsError=true bench/csharp/idle_buffers/capacity/Capacity.lean
```

For a fresh run use a machine with CPUs 0–4 available and a private
loopback namespace. On the measurement host namespace creation was
denied. The driver locked the fixed port and the other probes used
ephemeral ports. Run the timed waves with no other benchmark running.
The original runner and report call the combined build `inline`.

```bash
set -e
export DOTNET_PROCESSOR_COUNT=4
out=$(mktemp -d)
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$out/ref"
cp "$out/ref/objs/nginx" "$out/nginx"
bash "$d/writer/build.sh" "$out"
bash "$d/paced/client.sh" "$out" "$(mktemp -d)"
python -B -m "$m.writer.check" "$out"
python -B -m "$m.native" "$out"
taskset -c 0-3 python -B -m "$m.paced.run" "$out" probe
taskset -c 0-3 python -B -m "$m.paced.run" "$out" trials
python -B -m "$m.paced.report" "$out"
dotnet build verification/inspect -c Release --disable-build-servers
export WIRELAB_FIRST_FILL="$out"
python -B -m "$m.writer.native" "$out"
python -B -m unittest "$m.checked.test_bridge"
```
