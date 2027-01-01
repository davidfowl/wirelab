[Split-host trials](../) · [Performance #9](https://github.com/davidfowl/wirelab/issues/9)

# How much does the second timing stream cost?

**About 5.5% of one core for the local observer alone.** This is a
short shared-host control. A second process answered over local pipes.
The measurements exclude its CPU and any cost of SSH. Neither run
establishes Dsv7 clock accuracy.

At [6ec9d102](https://github.com/davidfowl/wirelab/commit/6ec9d102058da942443b2409b2152eb04a5a9131)
we ran four fresh five-second controls at 100/s in one private Linux
network namespace on 1 January 2027. All processes shared CPUs 0–3.
The C# origin used .NET 11.0.1 JIT, four visible processors, a 96 MiB
managed heap and the [frozen RC10 writer](../../observer/trials.md).
Each [plan](before/trial/plan.json) records archive, application, proxy
and route hashes. These runs had no separate CPU or memory cgroup.

| Order | Checked | Upload refused | Skipped | p99 due to checked reply | nginx CPU | Exit |
|---|---:|---:|---:|---:|---:|---:|
| [Off](before/trial/) | 493 | 5 | 2 | 303.12 ms | 3.28 s | 1 |
| [On](witness1/) | 499 | 1 | 0 | 251.93 ms | 3.13 s | 0 |
| [On](witness2/) | 488 | 0 | 12 | 246.55 ms | 3.11 s | 1 |
| [Off](after/trial/) | 493 | 2 | 5 | 218.98 ms | 3.29 s | 1 |

All 19 missed starts were late. Each origin returned its 32 MiB upload
credit and drained. The two unobserved controls span both observed p99s.
These runs cannot isolate the effect on latency. All four are retained,
including their misses. The zero exit applies only to a short control.

| Observer | Probes | CPU time | Pair elapsed | Largest gap between stamps |
|---|---:|---:|---:|---:|
| First | 1,882 | 574.27 ms | 10.478 s | 54.72 ms |
| Second | 1,936 | 583.83 ms | 10.710 s | 38.41 ms |

The probe loop aims for 5 ms between sends. The observed gaps show why
this interval cannot be used as a clock bound. CPU includes the first
exchange and recording, while pair elapsed covers workload startup,
traffic, recovery and exit. Codex reviewer `rc10_strict_review` checked
the original records, plan hashes, timing coverage, counts and percentiles.
The [control reader](run.py) replays turns and nginx attempts. The service
audit rejects local controls.

## Reproduce

Read the retained JSON and compressed JSON lines from the repository root.

```sh
python3 -B -m bench.soak.origin.split.witness_control.run
```

To repeat the same sequence with a new output directory, use the
[reviewed writer archive and nginx](../../observer/trials.md). The helper
starts a fresh host per row and runs the local responder only in the two
middle rows. Read each row's errors even when the helper finishes.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=4 DOTNET_GCHeapHardLimit=0x6000000
prlimit --nofile=512:512 python3 -B tools/netns.py taskset -c 0-3 \
  python3 -B -m bench.soak.origin.split.witness_control.run --run "$out" "$writer" "$nginx"
```
