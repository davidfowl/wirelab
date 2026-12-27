# Does the first-read saving survive a paced workload?

[Memory #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Original comparison](../) · [48 launches](trials.jsonl) ·
[Eight allocation probes](probe.jsonl) · [Recount](report.py)

**Keep the current C# server.** The experimental first read saved
101–106 allocated bytes per GET in the separate probes. It used less
process memory than both controls in every round. Paired CPU rose
1.43% at four senders, failing the same gate as before. The three
[proof links](../#which-checks-survived) remain open.

The **stock Native AOT** server used less idle memory and less
server CPU per GET than four-worker nginx in all 24 pairings. It
ended above nginx in every pairing. That gap persists even on
the experimental build. These results apply to a three-byte GET.

| Senders | Build | Idle → end MiB | Server / client CPU µs per GET | Exchange p99 ms | Scheduled p99 ms | Late waves / 576 |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 4 | Stock | 4.54 → 15.00 | 14.89 / 16.33 | 0.52 | 121.36 | 37 |
| 4 | Inline | 4.52 → 14.42 | 16.95 / 17.69 | 0.68 | 169.45 | 54 |
| 4 | Repeat | 4.55 → 15.00 | 15.82 / 17.11 | 0.61 | 115.10 | 45 |
| 4 | nginx | 8.16 → 8.76 | 29.17 / 24.83 | 0.93 | 108.22 | 184 |
| 1,000 | Stock | 4.51 → 17.00 | 15.10 / 21.78 | 44.81 | 101.23 | 48 |
| 1,000 | Inline | 4.47 → 14.48 | 16.54 / 23.43 | 66.55 | 155.01 | 55 |
| 1,000 | Repeat | 4.55 → 16.34 | 15.18 / 21.55 | 49.01 | 160.20 | 45 |
| 1,000 | nginx | 8.16 → 8.78 | 29.24 / 29.36 | 51.31 | 88.69 | 89 |

Medians of six launches except for total late waves. **4,608,000
measured replies passed.** Of 557 waves that missed the next target,
279 took less than 50 ms from actual release to last reply. Counting
from release would have hidden half the misses. One four-sender
nginx launch missed 94 of 96 targets. Another missed only six.

| Inline vs paired controls | End PSS | Server CPU | Scheduled p99 |
| ---: | ---: | ---: | ---: |
| 4 senders | −4.13% | +1.43% | +19.17% |
| 1,000 senders | −11.47% | −0.86% | +24.44% |

The largest CPU gap between identical stock copies reached 57.22%
of their mean. No cgroup throttling was recorded in the ordinary
runs. This does not rule out contention. The timing variation
precludes attributing a speed change to the edit. The allocation
and PSS findings repeated even with different pacing.

Codex reviewer `handover_bound` repeated the report and nine focused
tests from a separate archive at 766b3293. An independent recount of
the JSON matched the paired CPU and memory changes, the nginx
comparisons and the 557 and 279 wave counts. This checks the stored
observations. It does not replicate the traffic on a second machine.

[Three groups in each process](retained/) grew stock Native AOT
to 39.36–41.52 MiB. The first group alone understated memory use.
All 1,000 original sockets in the final group still served a checked
GET after the quiet interval.

## What counts as late?

The [Go driver](pace.patch) targets 1,000 GETs every 50 ms. Each
burst uses all 1,000 warmed connections. Four senders each take 250
sockets in turn, or 1,000 senders each use one. The barrier waits for
every checked reply before the next burst can start. When a wave is
late the driver keeps the original schedule and catches up. There are
no dropped waves, retries or replacement sockets. A final GET on each
original socket after sampling verifies reuse.

This targets 20,000 GET/s **in bursts**. A slow peer can delay the
whole next wave. The measured interval starts at the first release
target and ends after the 96th wave finishes, with only 95 scheduled
gaps. Dividing completed GETs by that interval can exceed 20,000 even
with perfect pacing. This workload cannot establish peak capacity.

Suppose the first wave takes 70 ms. The second is due at 50 ms and
starts 20 ms late. Even a 40 ms second wave would finish at 110 ms,
10 ms beyond its target. Counting only waves longer than 50 ms misses
that second delay. The [virtual-clock test](pace_test.go.in) delays
the first reply and checks the next releases at 70 and 100 ms.
Sleeping a full period after each completed wave in a disposable
copy instead produced releases at 120 and 170 ms. The test failed.

For each release, the [Lean proof](Waves.lean) separates time waiting
for the previous wave to finish from any remaining delay before the
driver opens the gate. It also checks the strict comparison with the
next target. Finishing exactly on time passes. [Replay](clocks.py)
uses nanoseconds before rounding, including for the last wave.
Lean and Python agreed on all 5,376 waves including the separate
768,000 probe GETs. Both assume the timestamps and launch labels
are accurate. For one request the full interval has three parts.

* **Release lag** from scheduled target to actual release
* **Dispatch** from release to write start, including turns behind
  other sockets on the same sender
* **Exchange** from write start to complete validated reply, including
  client and kernel work

Release p99 omits lag. Scheduled p99 includes all three. Adding their
separate p99s would combine observations from different GETs. The
[client clocks](../../../../scale/active/) cannot isolate handler
execution. The archive retains lag, span and peak waits per wave plus
quantiles per launch. It cannot reproduce ranks from individual GETs.

## What stayed the same?

The C# binaries match [the earlier study](../trials.jsonl) and nginx
matches the [four-worker comparison](../../conserve/trials.jsonl).
Both .NET 11 Native AOT builds use server GC and zero-byte readiness.
Only the private candidate inlines the initial Fill. Repeat starts a
fresh copy of the exact stock binary. The four-worker nginx reference
serves a file with sendfile. The C# store serves the same three bytes
from memory. Include the nginx master and all four workers in PSS
and CPU. Each process starts with a readiness dial. Take idle PSS,
PUT the value, warm each socket once, then take warm and end PSS
around the 96 waves. PSS excludes socket buffers in the kernel.
These point samples cannot identify live objects or peak memory.

[Before capture](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8126178587)
we retained all six permutations of stock, inline and repeat per
sender count. nginx follows the trio in odd rounds and precedes it
in even rounds. For each round divide inline by the mean of its two
controls, then take the median of those ratios. The [original
gates](../../conserve/Gates.lean) require lower end PSS than both
controls every round and median paired server CPU no higher at
either sender count. The earlier failures still count.

## Reproduce

Linux x64, AMD EPYC 9V74, CPUs 0–3 for hosts and CPU 4 for Go with
one scheduler thread available to execute Go code. The runner checks
affinity at both barriers. These are disjoint CPU sets on a shared
machine with a common four-CPU quota. The cgroup counters include
other workloads. CPU time for the client and server comes from their
own process clocks. New pacing and CPU placement changed together.

Use Go 1.27.5, .NET SDK 11.0.101 with runtime 11.0.1, Lean 4.19.0 and
nginx 1.31.12. Retain caf0ee68 for the pinned C# sources and client.
Replay the committed results without rebuilding the servers.

```sh
source env.sh
m=bench.deployment.footprint.first_fill.paced
python -B -m "$m.report"
python -B -m unittest "$m.test_report" "$m.test_clocks"
```

For new runs use a fresh output directory and keep CPU 4 available
to taskset. The paced build replaces only the client in that directory.
Reserve the machine for the duration of both commands.

```bash
set -e
export DOTNET_PROCESSOR_COUNT=4
dir=bench/deployment/footprint/first_fill
out=$(mktemp -d)
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$out/ref"
cp "$out/ref/objs/nginx" "$out/nginx"
bash "$dir/build.sh" "$out" "$(mktemp -d)"
bash "$dir/paced/client.sh" "$out" "$(mktemp -d)"
taskset -c 0-3 python -B -m "$m.run" "$out" probe
taskset -c 0-3 python -B -m "$m.run" "$out" trials
python -B -m "$m.report" "$out"
```
