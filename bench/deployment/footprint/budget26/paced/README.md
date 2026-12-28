# Can the C# store stay below nginx on paced 1 KiB replies?

[Memory target #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Decision before timing](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8142405621) ·
[Ordinary runs](trials.jsonl) · [Allocation probes](probe.jsonl) ·
[Reproduce](#reproduce)

**The experimental store stayed under 9 MiB by the median, just above
four-worker nginx. Keep the shipping server and collector settings.**
With 1,000 senders it took less server CPU per request than stock,
but scheduled p99 rose 18.86%. Four senders missed different targets.

## How close did we get?

All 4,608,000 timed GETs passed. Each row gives medians of six launches.
CPU is process time per timed GET. Late waves are totals across the six
launches, with a miss if even one reply was unchecked at the next target.

| Senders | Server | Ready → end MiB | Server / client CPU µs | Scheduled p99 ms | Late waves / 576 |
| ---: | --- | ---: | ---: | ---: | ---: |
| 4 | Stock | 4.57 → 15.09 | 11.84 / 12.36 | 60.84 | 13 |
| 4 | Combined | 4.55 → 8.95 | 11.19 / 12.61 | 34.49 | 6 |
| 4 | Stock repeat | 4.59 → 15.05 | 11.34 / 12.36 | 29.85 | 12 |
| 4 | nginx | 8.17 → 8.76 | 19.85 / 19.46 | 81.30 | 29 |
| 1,000 | Stock | 4.60 → 16.47 | 11.66 / 16.14 | 49.48 | 13 |
| 1,000 | Combined | 4.55 → 8.96 | 10.62 / 14.64 | 60.05 | 9 |
| 1,000 | Stock repeat | 4.59 → 15.28 | 11.35 / 14.82 | 50.93 | 11 |
| 1,000 | nginx | 8.17 → 8.77 | 18.12 / 20.78 | 46.69 | 11 |

Combined used less memory at ready and **136–243 KiB more at end**
than nginx in all 12 comparisons. It used less server CPU per GET
in all 12, with median paired savings of 41.73% and 40.71% respectively.
nginx ran first or last, alternating by round. Different applications,
a shared machine and a fixed arrival schedule limit the comparison.

## Which checks missed?

The three C# runs used every launch order once. Compare combined to
the mean of two fresh stock processes in the same round, then take the
median of six percentage changes. A ratio of column medians can give
a different answer. Require lower end PSS than **both** stock runs
every time, no throughput loss and no increase in the other measures
below. Bold values missed. Both sender counts must pass.

| Senders | End PSS | Server CPU | GET/s | Release p50 | Release p99 | Exchange p99 | Scheduled p99 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | −40.57% | −0.20% | +0.005% | **+2.55%** | −19.47% | **+6.73%** | −49.25% |
| 1,000 | −43.53% | −4.76% | +0.083% | −3.66% | **+6.85%** | **+22.55%** | **+18.86%** |

End PSS beat both controls every time. CPU passed the numerical rule,
but identical builds differed by up to 37.24% on CPU and 159.38% on
scheduled p99. No measured window recorded cgroup throttling. These
runs do not resolve a speed difference. Release latency begins when the
driver opens the gate. Exchange begins at the write. Scheduled latency
includes lateness before release. All end after checking the reply.

Eight additional launches measured allocation separately. The combined
store allocated 193–196 B/GET against 410–411 B/GET for stock. During
the measured waves it recorded 9–10 Gen 0 collections against 4–5.
These probes confirm the collector setting and allocation difference.
They cannot attribute the ordinary runs' delays to a particular GC.

## What changed since the three-byte experiment?

The [previous experiment](../) reached about 9 MiB with three-byte
replies. Its four-sender throughput and median latency missed the
target. This time we checked every byte of a 1 KiB value, sent requests
on a fixed clock and reserved a separate CPU for the driver. This
changes several conditions together. Keep the original misses visible.

The **combined** trial uses the [projected store](../../projected_store/),
[inlined first read and smaller initial writer](../../first_fill/writer/),
and a 2 MiB Gen 0 maximum budget. A PUT prepares a response that this
application never mutates. This saves allocations on reads while keeping
one more object per key. Both the application and library differ from
stock. A Gen 0 budget controls collection frequency. It does not cap total process
memory. No hard limit or forced collection was used.

Each ordinary launch warmed 1,000 sockets with one GET apiece. The
driver scheduled 96 waves of 1,000 GETs at 50 ms intervals. It waited
for every response before releasing the next wave, keeping the original
targets after delays. It verified reuse with one final GET per socket,
without replacing connections. We checked 1,000 established sockets
before and after timing. PSS divides shared resident pages between
processes. The end sample is taken after the timed waves with all
peers still open. It excludes kernel memory and can miss earlier peaks.

The .NET 11 Native AOT processes used server GC and 1,024 connection
slots. The nginx 1.31.12 master and all four workers count towards
PSS and server CPU. nginx used a file and sendfile while the C# app
read from memory. The servers ran on CPUs 0–3 and the Go driver on
CPU 4, sharing a four-CPU cgroup quota. Pacing targets 20,000 GET/s
with 95 gaps. A small change in the final wave can shift measured
throughput. This cannot establish maximum capacity.

## Where was each GET at the deadline?

The [driver](../../first_fill/paced/) uses one monotonic clock.
A 50 ms target covers the whole wave, including delays before release.
The 20 s socket timeout is separate. Each `progress` row stores five
counts in order, followed by a subset of the second count.

1. The previous barrier or driver had yet to release this wave.
2. The wave was released and this write had yet to start.
3. The write started and had yet to return.
4. The write returned and the reply check had yet to finish.
5. The entire reply passed by the deadline, including exact ties.

For the combined store, the five totals were as follows.

| Senders | Unreleased | Before write | In write | Awaiting check | Checked |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | 2,000 | 1,588 | 2 | 14 | 572,396 |
| 1,000 | 1,000 | 2,081 | 1 | 4,257 | 568,661 |

In round 2, four senders, wave 8, the client checked 624 replies
by the deadline. Four writes had returned with replies still unchecked.
All 372 remaining GETs were behind a predecessor. In the same round
with 1,000 senders, wave 80, all writes returned by the deadline and
723 replies remained unchecked. Wave numbers here start at one.

Across the six four-sender launches, all 1,588 GETs still waiting
to start after release were behind an unfinished predecessor.

The sixth count records how many in group 2 had an unfinished
predecessor on the same sender. With four senders each handles 250
sockets in sequence. If its first GET is still in flight after 50 ms,
249 more can miss their target without starting a write. With 1,000
senders there is no such predecessor. These marks alone cannot say
when a request reached the server. See the [separate server-side
measurements](../../residency/reply/) for that distinction.

[Lean](Deadline.lean) proves the five cases are disjoint and exhaustive
for ordered timestamps. Replay compares Python and Lean for all 15
ordered combinations of before, equal and after the deadline.
[Lane arithmetic](Lanes.lean) relates pending requests to unfinished
predecessors on a serial sender and bounds the number behind them.
These results assume ordered observations and the stated assignment
of sockets to senders. The archive retains counts, per-wave maxima
and launch percentiles. It cannot reconstruct individual GET timings.

[Replay](report.py) also compares every wave with the [Lean clock
rules](../../first_fill/paced/Waves.lean) and every adjacent pair
with the [Vigil model](../../../../../vigil/models/pacing.vigil).
Vigil checks the original target, barrier order and expected deadline
misses. A successful replay preserves recorded misses. It does not
certify the server's response time. Lean and the replay agreed on
5,376 wave decisions. Vigil agreed on 4,560 adjacent pairs from the
ordinary runs and 760 from the probes. Reviewer `allocation_review`
independently recomputed the paired results and deadline counts from
the same 48 ordinary records.

## Which implementation checks ran?

Both ordinary Native AOT binaries passed [application checks](check.py)
at their measured settings, including replacement during reads,
conditionals, pipelines, 535 EOF cases and 45 field and reuse GETs each.
Lean checked EOFIL, HeadEOF and HeadPaths. The [compiled input check](../../first_fill/checked/bridge.py) uses
the managed inputs to the native compiler. The compiler, runtime,
operating system and recording code remain trusted.

## Reproduce

Use Linux x64, .NET SDK 11.0.101, runtime 11.0.1, g++, Go 1.27.5,
Lean 4.19.0 and the repository's Blood toolchain. Run from the root.
For fresh runs reserve CPUs 0–4, use cgroup v2, unset runtime overrides,
and fetch the pinned nginx source. Use `python tools/netns.py` where
available. Namespace creation was denied here, so we used the shared
loopback port lock.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=4
umask 077
ulimit -c 0
d=bench/deployment/footprint
m=bench.deployment.footprint.budget26.paced

# Offline replay
bash scripts/ci/vigil.sh
lean -DwarningAsError=true "$d/budget26/paced/Lanes.lean"
python -B -m "$m.report"
python -B -m unittest "$m.test_progress" "$m.test_report"

# Fresh builds and measurements. Keep timing separate from compilation.
out=$(mktemp -d)
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$out/ref"
cp "$out/ref/objs/nginx" "$out/nginx"
bash "$d/first_fill/writer/growth/client.sh" "$out"
for variant in stock combined; do
    bash "$d/budget26/build.sh" "$out" "$variant"
done
python -B -m "$m.inputs" "$out"
for mode in probe trials; do
    taskset -c 0-3 python -B -m "$m.run" "$out" "$mode"
done
taskset -c 0-3 python -B -m "$m.check" "$out"
python -B -m "$m.report" "$out"
dotnet build verification/inspect -c Release --disable-build-servers
python -B -m bench.deployment.footprint.first_fill.checked.bridge \
    "$out/stock-ordinary/Http11.dll" "$out/combined-ordinary/Http11.dll"
```

The [builder](../build.sh) exports 1e3bb3f8. Both ordinary servers and
both diagnostic servers matched the earlier native executables byte
for byte. [Input checks](inputs.py) verify compiler options, host and
library digests and report native link differences. The nginx binary
matched the [earlier 1 KiB experiment](../../first_fill/writer/growth/).
The Go client was rebuilt from the pinned source and tested before
timing. Its executable digest can depend on the build directory.
