# Does conserving GC memory help at 1,000 connections?

**Keep the default.** With 1,000 senders, setting
`DOTNET_GCConserveMemory=9` on a Native AOT app saved a median 1.14%
of process memory against paired controls. Server CPU rose 6.84%.
The candidate used less memory than both controls in only two of six
rounds. The [memory target](https://github.com/davidfowl/wirelab/issues/296)
remains open.

## What would an operator see?

[60 ordinary launches](trials.jsonl), **5,760,000 timed GETs**.
Each cell is a median of six launches. The same 1,000 sockets stay
open in both workloads. The repeat column uses a fresh process with
the same binary and settings as stock.

| Senders | Server | Idle MiB | After warmup MiB | End MiB | Server CPU µs/GET | GET/s | Exchange p99 ms | Release p99 ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | AOT stock | 4.65 | 8.19 | 15.06 | 17.99 | 43,877 | 0.67 | 53.88 |
| 4 | AOT conserve | 4.63 | 8.27 | 15.16 | 15.42 | 50,092 | 0.54 | 51.60 |
| 4 | AOT repeat | 4.70 | 8.24 | 15.71 | 17.30 | 43,640 | 0.67 | 62.01 |
| 4 | Go | 5.63 | 27.57 | 41.01 | 59.24 | 25,611 | 0.90 | 69.76 |
| 4 | nginx, four workers | 8.17 | 8.76 | 8.78 | 28.83 | 35,664 | 0.61 | 53.05 |
| 1,000 | AOT stock | 4.69 | 8.22 | 17.46 | 15.00 | 87,332 | 15.52 | 19.29 |
| 1,000 | AOT conserve | 4.67 | 8.26 | 17.12 | 14.56 | 86,046 | 15.11 | 34.21 |
| 1,000 | AOT repeat | 4.68 | 8.25 | 16.26 | 14.12 | 87,752 | 16.93 | 24.66 |
| 1,000 | Go | 5.64 | 27.55 | 41.42 | 34.59 | 57,449 | 28.19 | 37.33 |
| 1,000 | nginx, four workers | 8.17 | 8.75 | 8.79 | 19.53 | 71,532 | 16.46 | 23.22 |

In every round both stock launches had lower idle PSS than nginx and
lower final PSS than Go. Both ended above nginx. One place to look next
is **growth after warmup**. At 1,000 senders stock started the timed
interval at 8.22 MiB, below nginx at 8.75. Stock ended at 17.46 MiB,
including 14.97 MiB of anonymous PSS. The separate mapping walk put
2.38 MiB in the AOT image. Anonymous memory includes the GC heap,
thread stacks and other native allocations. We cannot attribute all
of it to live connections.

A wave of 1,000 senders does not mean 1,000 handlers ran together.
The client measured the overlap from each completed write until
the corresponding reply was checked. All 1,000 intervals overlapped
in only 71 of 576 waves for the conserve setting and 95 and 74 waves
for the defaults. The two stock processes spent less CPU per GET
than four-worker nginx in every matched round on this host.

## Why launch the default twice?

The [rule set before timing](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8125527123)
requires lower end PSS than both defaults in every round and no increase
in median paired CPU in either workload. In each round divide the candidate
by the mean of the two controls, then take the median of those six ratios.
Dividing the column medians above answers a different question.

| Senders | Paired PSS | Paired server CPU | Paired release p99 | Rounds below both on PSS |
| ---: | ---: | ---: | ---: | ---: |
| 4 | −0.05% | −9.99% | +0.26% | 2/6 |
| 1,000 | −1.14% | +6.84% | +12.07% | 2/6 |

The CPU difference between identical stock copies ranged from −32.8%
to +87.3% at four senders and −36.7% to +21.0% at 1,000. This noise
precludes attributing a speed difference to the knob. [Lean](Gates.lean)
checks the median arithmetic and strict comparisons on the recorded
values against [Python's exact fractions](report.py). It assumes
accurate counters and correct assignment of equal work to each row.

[Eight separate instrumented runs](probe.jsonl) verified server GC on
four processors and reported GCConserveMem 0 or 9 respectively. The
ordinary executable has no counter code. The diagnostic builds allocated
409–419 bytes per GET, including measurement overhead. All eight recorded
four or five generation-zero collections, one generation-one collection
and zero generation-two collections in the measured interval. No inference
about long-run GC behavior follows from these short runs.

Codex reviewer admission_gap_reviewer independently recomputed the
comparisons from a separate archive of e863c833. All 6,528,000 timed
GETs were accounted for. The files retain per-wave durations, peak
overlaps and latency quantiles. Raw per-request clocks were checked
during capture, so the archive cannot independently reconstruct
percentile ranks.

## What was held constant?

[Build](build.sh) once. Launch the same .NET 11 server GC binary twice
at defaults and once with only `DOTNET_GCConserveMemory=9`. No forced
collection, heap walk or counters in the timed servers. One independent
launch per measurement. Each workload uses all six permutations of
the three .NET launches. Go and nginx bracket the trio, swapping places
each round. The [earlier knob trial](../../smallest/knobs.csv) also set
the first-generation size and cannot isolate this option.

Every process starts with a readiness dial and a PUT of three bytes.
We measure idle PSS just before the PUT. The [scale client](../../../scale/active/main.go)
opens 1,000 sockets with four warmers. One warmup GET per socket.
Then 96 rounds, exactly one GET per socket per round. Four senders
take 250 sockets each in fixed strides, or 1,000 senders each take one.
The [client change](lanes.patch) keeps all sockets open through the end
sample and checks one more reply on every original socket. No retries.
Every measured GET verifies the status, framing and three bytes.

The [runner](run.py) checks 1,000 established server endpoints before
and after timing. CPU is Linux process time from the go signal to the
done signal. Client CPU and request timestamps are separate. Throughput
uses the client's timed interval. Each round finishes before the next
starts. Release to write start includes waiting behind other requests
on the same sender, especially with four senders. Exchange starts at
the write and ends on validated reply. Quantiles cannot be subtracted.

PSS is Linux proportional set size, excluding kernel socket buffers.
For nginx include the master and four workers for both CPU and PSS.
The stores and nginx serve identical bytes. nginx uses sendfile on a
file where the Go and .NET handlers use memory. Each server runs on
the same four CPUs as its driver. This is a short early reuse workload.
Longer pressure, JIT, remote clients, uploads and production latency
remain separate questions.

## Repeat

Linux 6.18.64 x64, AMD EPYC 9V74, four CPUs of quota, .NET SDK 11.0.101,
runtime 11.0.1, Go 1.27.5, nginx 1.31.12 and Lean 4.19.0. Server sources
at 231405aa. The recorded run reused the local comparison nginx. Reserve
four CPUs and run without other timing jobs. Use the same pinned
[nginx build](../../../../comparison/boundary/build-nginx.sh) with DAV.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=4
dir=bench/deployment/footprint/conserve
m=bench.deployment.footprint.conserve
out=$(mktemp -d)
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$out/ref"
cp "$out/ref/objs/nginx" "$out/nginx"
bash "$dir/build.sh" "$out" "$(mktemp -d)"
taskset -c 0-3 python -B -m "$m.run" "$out" probe
taskset -c 0-3 python -B -m "$m.run" "$out" trials
python -B -m "$m.report" "$out"
```

To replay the committed results and check the altered-record controls,
run these from the repository root after sourcing env.sh.

```bash
python -B -m bench.deployment.footprint.conserve.report
python -B -m unittest bench.deployment.footprint.conserve.test_report
```
