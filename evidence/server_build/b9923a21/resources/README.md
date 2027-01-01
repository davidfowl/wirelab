[Server RC10](../) · [Release limits](../../../../bench/soak/origin/#release-limits) · [Earlier misses](../../97696b55/resources/level/)

# Can the private C# origin recover under pressure?

Each run uses the [RC10 library](../dotnet.json) on .NET
11.0.1 JIT. The origin runs alone in a Linux cgroup with four CPUs,
512 MiB, no swap and a 96 MiB GC heap limit. It inherits soft and hard
descriptor limits of 512. Each run starts on a fresh VM. nginx, the
observer and the driver share those CPUs outside the origin group.
That arrangement can show what the origin retained. It cannot qualify
[separate-host throughput](../../../../bench/soak/origin/split/).

## Resource decision for the private origin

**Accepted with one exception on 31 December 2026.** David Fowler
accepted the 3.8% allocation overrun in [run 53002613578](writer/half/score.json).
Use the [revised writer](writer/measured.json) and default array pool.
The scope is one C# listener serving the private route. The original
app and the larger pool are outside this decision.

| Check | 100/s | 200/s |
|---|---:|---:|
| Steady offers checked | 59,906 of 60,000 | 119,854 of 120,000 |
| Fewest checked in any lane in 30 s | 146 of 150 | 297 of 300 |
| Slowest small GET | 69.81 ms | 93.99 ms |
| Peak open descriptors / queued connections | 80 / 16 | 83 / 21 |
| Managed KiB above payload per checked reply | 99.65 of 96 | 43.91 of 48 |
| Recorded local result | Exit 1, allocation miss | [Exit 3, local checks clear](writer/mixed/score.json) |

The 100/s process allocated 23,104,574,176 bytes. Subtracting
16,991,757,365 checked upload bytes leaves 6,112,816,811 bytes.
That exceeds the 5,888,999,424 byte allowance by **223,817,387 bytes**.
This is allocation over ten minutes. Peak RSS stayed below 176 MiB
and the group stayed below 384 MiB. Both runs had zero listen drops
or overflows and recovered all 32 MiB of credit within 787 ms.

The [waiter](writer/waiter.json) and [20 waves](writer/waves.json.gz)
used the same assemblies. The maximum quiet RSS fell from 139,108 KiB
in the first ten waves to 138,428 KiB in the last ten. Codex
`allocation_review` independently reviewed the default-pool results.
The [scorer](../../../../bench/soak/origin/trial.py) and all thresholds
stay unchanged. The exception grants no allowance to future runs.
Keep the [separate-host performance decision](../../../../bench/soak/origin/split/)
and the [all-server issue](https://github.com/davidfowl/wirelab/issues/4) open.

## Should we keep more arrays in the shared pool?

**Keep the default pool.** We [required all four checks to pass](https://github.com/davidfowl/wirelab/issues/4#issuecomment-8260353381)
with the same settings. Allowing [64 arrays per partition](pool/array-pool.txt)
passed the [64-slot waiter](pool/waiter.json) and [20 recovery waves](pool/waves.json.gz).
The waiting GET finished in 264.32 ms from dial. The slowest wave
recovered in 44.49 ms. Both ten-minute runs missed on managed allocation
alone. The default has the accepted miss at 100/s.

| Rate | Checked | Refused | KiB above payload / limit | Peak RSS | Peak group | Worst window p99 | Most CPU seconds in 30 s |
|---|---:|---:|---:|---:|---:|---:|---:|
| [100/s](pool/half/score.json) | 59,876 | 124 | 102.21 / 96 | 160.13 MiB | 155.66 MiB | 35.41 ms | 53.22 |
| [200/s](pool/mixed/score.json) | 119,889 | 111 | 49.90 / 48 | 158.63 MiB | 157.67 MiB | 19.93 ms | 34.97 |

All 180,000 steady offers started. Each refusal matched one upstream
503. No steady attempt failed or skipped. The [100/s run](https://github.com/davidfowl/wirelab/actions/runs/53004679541)
exceeded the allowance by 380,879,916 bytes and the [200/s run](https://github.com/davidfowl/wirelab/actions/runs/53004685680)
by 233,064,946 bytes. The [app and library](pool/dotnet.json) matched the
revised writer below. Fresh VMs, different amounts of background work
and a different counter build limit timing comparisons. These runs give
no reason to raise the pool limit or to keep tuning it.

## Did a reusable writer meet the allocation budget?

**Only at 200/s with the default pool.** Each run lasts ten minutes.
The managed allocation figures subtract verified upload payloads once,
then divide by the number of checked steady replies. Every scenario has
the same six slow clients, six stalled readers, eight reset lanes and
bursts of sixteen uploads. Halving the steady rate does little to reduce
that work. The 100/s budget therefore allows twice as many bytes per
checked reply.

| App and rate | Checked | Refused | Gross KiB | Above payload | Limit | Worst window p99 | Peak RSS |
|---|---:|---:|---:|---:|---:|---:|---:|
| [Original 100/s](half/score.json) | 59,941 | 59 | 415.90 | **130.91 KiB** | 96 KiB | 19.59 ms | 159.45 MiB |
| [Revised 100/s](writer/half/score.json) | 59,906 | 94 | 376.64 | **99.65 KiB** | 96 KiB | 38.07 ms | 159.02 MiB |
| [Original 200/s](mixed/score.json) | 119,934 | 66 | 207.35 | **56.90 KiB** | 48 KiB | 22.83 ms | 158.58 MiB |
| [Revised 200/s](writer/mixed/score.json) | 119,854 | 146 | 190.84 | 43.91 KiB | 48 KiB | 38.19 ms | 158.64 MiB |

All 360,000 steady offers started. The driver verified each reply or
matched an explicit upload refusal to one upstream 503. None skipped
or failed. Each lane checked at least 95% in every window.

| Run | Most CPU seconds in 30 s | Peak group | Most queued | Most FDs | Recovery |
|---|---:|---:|---:|---:|---:|
| [Original 100/s](https://github.com/davidfowl/wirelab/actions/runs/53002166835) | 35.21 | 156.98 MiB | 12 | 80 | 462 ms |
| [Revised 100/s](https://github.com/davidfowl/wirelab/actions/runs/53002613578) | 53.81 | 154.97 MiB | 16 | 80 | 787 ms |
| [Original 200/s](https://github.com/davidfowl/wirelab/actions/runs/52998370749) | 41.49 | 153.90 MiB | 12 | 84 | 490 ms |
| [Revised 200/s](https://github.com/davidfowl/wirelab/actions/runs/53002600984) | 61.33 | 157.22 MiB | 21 | 83 | 780 ms |

The revised application used less allocation per reply. It also saw
higher CPU, latency and refusals in both comparisons. These were single
runs on different VMs. The driver completed different numbers of bursts
and resets. The 200/s runs used different kernels, observer revisions and counter builds. We cannot
attribute the timing differences or the entire allocation delta to the
writer. Neither a speed claim nor a repeatability claim follows.

## Why did the original app fail at 200/s?

**Allocation exceeded the limit by 1,093,621,581 bytes in ten minutes.**
The [original run](https://github.com/davidfowl/wirelab/actions/runs/52998370749)
stayed within its memory limits. Allocation measures the bytes the GC
had to manage over time. RSS measures resident pages at an instant.

The [application counters](mixed/score.json) increased by 25,465,551,656
bytes. We credited 1,645,192,155 bytes of checked steady uploads and
16,831,741,952 bytes from 4,013 checked burst uploads. Dividing by
119,934 checked steady replies gives 207.35 KiB gross and **56.90 KiB
above payload** against 48 KiB allowed. The cost includes aborted
downloads, refusals, stalls and background traffic. Codex reviewer
`review24` independently reproduced the miss.

All 120,000 steady requests started. The 66 refusals were uploads with
a single upstream 503. No steady attempt failed or skipped its turn.
The worst lane checked 298 of 300 offers in a window. The group peaked at
153.90 MiB and RSS at 158.58 MiB. Across 1,424 observations the accept
queue peaked at 12 and descriptors at 84. Recovery took 489.70 ms.

## What changed in the application?

The [original download loop](https://github.com/davidfowl/wirelab/blob/b9923a21/bench/soak/csharp/Program.cs#L27-L37)
captured a new offset in a delegate for each 16 KiB write. One 5 MB
download could create 306 such delegates. The [new loop](https://github.com/davidfowl/wirelab/blob/65a22762/bench/soak/csharp/Program.cs#L26-L44)
creates one writer per response. Only after the write finishes does the
offset advance. The byte pattern, segment sizes and asynchronous writes
stay the same. Other routes never construct that writer.

We pinned the [load app](writer/dotnet.json) to `65a22762` and kept the
library at `b9923a21`. Each job rebuilt both copies and checked the
RC10 kit before and after building the app. Only the app DLL and
its symbols changed. Both copies passed 14 route exchanges with and
without counters. The [new waiter](writer/waiter.json) took 12.04 ms
after the first upload started sending its body and 262.72 ms from
dial. The [20 new waves](writer/waves.json.gz) had a maximum
recovery time of 40.10 ms. RSS peaked at 146.84 MiB and the group at 116.54 MiB.
All quiet readings had 18 threads and the same two socket identities.
The original waiter and wave results below belong to the old app.
Codex reviewer `review24` independently replayed the four scored runs.

## Why are three observations incomplete?

A socket can close between listing the process descriptors and reading
a link. The monitor abandoned the entire observation after three such
races in succession. The driver still completed, but the queue history
ended early and the final allocation counter was missing. Keep all
three as exit 2. Each link contains the partial measurements.

| Application | Scheduled per second | Queue coverage | Run |
|---|---:|---:|---|
| [Original](half-incomplete/) | 100 | 138.04 s | [53000235271](https://github.com/davidfowl/wirelab/actions/runs/53000235271) |
| [Revised](writer/half-incomplete/) | 100 | 7.34 s | [53000664547](https://github.com/davidfowl/wirelab/actions/runs/53000664547) |
| [Revised](writer/mixed-incomplete/) | 200 | 406.25 s | [53000647328](https://github.com/davidfowl/wirelab/actions/runs/53000647328) |

The [observer fix](https://github.com/davidfowl/wirelab/commit/d674e3e1)
restarts a descriptor walk only for a vanished descriptor. The original
start time stays in the sample. The same one-second gap limit applies.
A [test](../../../../bench/soak/origin/split/test_queueing.py) reproduced
three successive closes and failed before the change.

## When all slots were occupied

**Both one-second deadlines passed.** The [waiter run](https://github.com/davidfowl/wirelab/actions/runs/52998376867)
went straight to the origin because nginx admits only 56 requests.
All 64 uploads received 100 Continue. The next GET waited in silence
for 250 ms. We then finished one upload.

| [Client observation](waiter.json) | Time |
|---|---:|
| Original upload completed after starting its body | 9.59 ms |
| GET checked after the same trigger | 10.46 ms |
| GET checked from dial, including the hold | 261.13 ms |
| Independent observer saw the GET connection half-close after the trigger | 10.63 ms |

The [observer](waiter.py) times the client action. It cannot timestamp
the server's internal slot release. All 66 exchanges completed, including
the credit query. All 32 MiB were free. The same two socket descriptors
remained before and after the run. The two queue samples bracket the
test and can miss its peak. The earlier [1,431 ms delay](../../../../bench/soak/origin/slots/)
remains unexplained. This run meets the [requested check on RC10](https://github.com/davidfowl/wirelab/issues/4#issuecomment-8221082922).

## Could we reuse all 32 MiB twenty times?

**Yes.** The [ten-minute run](https://github.com/davidfowl/wirelab/actions/runs/52997716847)
started a wave every 30 seconds. Each wave filled the budget with four
fixed-length and four chunked uploads. Each lacked one byte. A ninth
upload received 503 while a GET through nginx succeeded. Resetting one
upload freed exactly 4 MiB. Its replacement used that credit. We sent
all eight final bytes, checked eight checksums, made another GET and
observed all credit back with an empty queue.

| [Recorded observations](waves.json.gz) | RC10 | Limit |
|---|---:|---:|
| Recovery from the final bytes, median and worst | 41.23 and 45.50 ms | 5,000 ms |
| Peak process RSS | 158.37 MiB | 176 MiB |
| Peak cgroup charge | 129.61 MiB | 384 MiB |
| Quiet RSS growth between half-run maxima | 0.89% | 10% |
| Maximum observed open descriptors | 60 | 448 |
| Maximum observed accept queue | 1 | 56 |
| Longest interval spanning adjacent queue readings | 524.45 ms | 1,000 ms |

Process RSS can include pages charged to other groups. Keep both
measurements. Maximum quiet RSS went from 153.71 to 155.09 MiB. The
first quiet sample had 18 threads. The remaining 19 samples had 19.
The same two socket descriptors and inodes remained at every quiet
sample. No forced collection ran. The 1,492 queue readings showed no
listen drops or overflows. All 160 uploads, 40 proxied GETs and 132
credit queries completed. The host counted 20 overloads and 20 transport
failures from the deliberate refusals and resets, then drained.

The [shorter RC8 waves](../../97696b55/resources/level/) failed the
thread check and once saw a third socket. RC10 passed at the planned
cadence. The builds, machine and idle intervals differ, so this cannot
isolate which change mattered.

Codex reviewer `review24` independently matched the [archive hashes](archives.csv)
and [waiter](waiter-machine.txt) and [wave](recovery-machine.txt) machine records,
then recomputed both results. The compressed wave record expands to the
exact bytes from the original ZIP.

## How to repeat

On 31 December 2026 we used the [manual workflow](https://github.com/davidfowl/wirelab/blob/d51511ae8699eb29d245fb567d4023be4c765568/.github/workflows/origin-recovery.yml)
on GitHub's Ubuntu 24.04 runners. It checks the archived load ZIP,
rebuilds nginx from the pinned source and checks its executable digest.
Every job creates a fresh network namespace with loopback only.

```sh
revision=b9923a213f3c5b19a75e137ca252a088fd195573
gh workflow run origin-recovery.yml --ref main -f revision="$revision" -f workload=waiter
gh workflow run origin-recovery.yml --ref main -f revision="$revision" -f workload=recovery
```

Repeat the two continuous runs with `-f workload=half` and
`-f workload=mixed`. For the revised app append
`-f probe_revision=65a2276205b3ba8774af704f70c7cc923979a944` to each
of the four commands. This builds the new load app against RC10.
For the pool comparison also append `-f cache_upload_blocks=true`.

### Replay the saved observations

```sh
python3 -B -m evidence.server_build.b9923a21.resources.replay
```

The [replay](replay.py) matches the saved load manifests and library
hashes, recomputes all three waiter results and 60 waves, checks each steady turn
against nginx and compares the recalculated scores to the archived ones.
It prints the original verdicts. Exit 1 means a measured miss. Exit 3
means all local checks passed with a shared driver. The command itself
succeeds when the evidence agrees, including the recorded failures.
The incomplete observations have no score and are excluded.

[Archive names](archives.csv) distinguish each job's copies. The run,
artifact ID and digest identify the download. The replay requires no
downloads. Rechecking executable bytes requires the load ZIP. For the
revised app, pass its commit as `--probe-revision` to the
[archive verifier](../../soak.py). The original [library kit](../dotnet.json)
is the same throughout. The [measured manifest](writer/measured.json)
differs from the [waiter manifest](writer/dotnet.json) only in the
observer revision.
