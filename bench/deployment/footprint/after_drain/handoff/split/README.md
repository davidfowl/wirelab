# Does the memory saving survive Native AOT?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[What changed in the listener](../) · [Trials](trials.jsonl) ·
[GC samples](gc.jsonl) · [Reproduce](#reproduce)

**Yes, under repeated reconnects. Keep the shipping listener for now.**
The [scoped local](../direct.patch) reduced server proportional set size
(PSS) in all six rounds on each runtime, both with four peers waiting
and after they left. Server CPU per GET still missed the no-increase
target. This workload measures connection churn. It leaves the
1,000-open-connection comparison with nginx unresolved.

## What did separating the CPUs change?

The [earlier JIT run](../) shared CPUs with the client and measured
4,000 fresh GETs per process. Server CPU rose 2.89% and p99 rose
22.38%. Here the driver has its own CPU and the window is five times
longer. Either difference or host load could affect the comparison.

Each row shows six rounds. The three values in each group are medians
for **stock / scoped / identical stock repeat**. The change is the
median of six percentages, each relative to the mean of the two stock
runs **in that round**. This can differ in sign from comparing column
medians. See [all six changes per metric](report.py) via the replay.

| Metric | .NET 11 JIT | Change | Native AOT | Change |
| --- | ---: | ---: | ---: | ---: |
| Server CPU µs/GET | 159.07 / 158.29 / 156.53 | +0.53% | 99.09 / 97.63 / 103.64 | +0.64% |
| Client CPU µs/GET | 84.61 / 84.01 / 82.43 | −0.29% | 74.91 / 73.41 / 70.10 | +1.63% |
| GET/s | 10,354 / 10,472 / 10,723 | −0.99% | 12,523 / 12,781 / 13,497 | −1.85% |
| p50 µs | 202 / 198 / 198 | −0.92% | 164 / 164 / 161 | +1.49% |
| p99 µs | 1,298 / 1,459 / 1,223 | +6.79% | 890 / 748 / 685 | −0.12% |
| PSS MiB with four peers | 74.98 / 62.91 / 73.98 | −15.19% | 35.46 / 23.98 / 35.89 | −33.16% |
| PSS MiB after drain | 75.18 / 64.28 / 74.29 | −15.30% | 35.47 / 23.98 / 35.90 | −33.16% |

Identical server builds differed by up to 8.78% (JIT) and 15.01%
(AOT) in CPU, and 19.03% and 47.79% in p99. These samples do not
resolve a speed difference. A quieter repeat should keep both controls.

## Why is the gap much larger than the retained sockets?

The earlier JIT object walk found 460–473 kB less managed memory after
collection. In [eight separate processes](gc_probe.py) we measured
the same workload with [GC counters](../../../counters.patch).
The library bytes, runtime configuration and driver matched the
ordinary runs. We reversed the order for the second pass.

| Runtime and pass | Gen 0 count at drain, stock → scoped | Last GC committed MiB at drain | Used MiB after forced collections | PSS MiB after forced collections |
| --- | ---: | ---: | ---: | ---: |
| JIT 1 | 8 → 11 | 32.57 → 21.55 | 1.82 → 1.43 | 47.47 → 47.24 |
| JIT 2 | 7 → 12 | 30.95 → 21.68 | 1.85 → 1.38 | 58.33 → 58.78 |
| AOT 1 | 8 → 11 | 31.62 → 19.06 | 1.71 → 1.35 | 8.41 → 7.68 |
| AOT 2 | 8 → 14 | 31.36 → 20.74 | 1.69 → 1.24 | 7.13 → 7.40 |

Each process had one Gen 1 and zero Gen 2 collections before the final
control. The scoped builds collected Gen 0 more often. The last GC
reported 9–13 MiB less committed memory. Allocation per GET went up
in one pass and down in the other on both runtimes. After two forced
full collections with a finalizer wait between them, PSS differed by
less than 1 MiB in either direction. These observations are consistent
with a change in GC behavior. Committed bytes measure heap capacity
at the last collection. They cannot identify which pages were resident
or which objects survived in AOT. We never forced GC in timed runs.

## What did Vigil catch?

All four measured stores passed [535 EOF cases and 45 field and reuse
GETs each](store_check.py). We also compiled a [separate native
consumer](native_check.py) against the same library inputs and checked
accept failures, retry, timer refusal and recovery.

The [one-slot scenario](../../../../../../vigil/models/accept_retry.vigil)
injects a session setup failure after accept. The reporter itself
throws. Both builds reported once, requested zero accept retries and
served the next GET. Removing the phase guard still produced the
expected 204, but lost the report and requested one retry. Vigil
caught the wrong classification in the [native observations](native.trace).
Replay pins the scenario and expected verdicts independently of the trace.
These are terminal counters for one injected failure. They establish
neither timing nor general recovery under memory pressure. The native
compiler, GC and the correspondence of the counters to events remain
trusted. No native frame inspection was performed.

## How to read the clocks

- All 1,080,000 loopback GETs passed across 36 processes. Four senders
  used four connections and a 1,024-slot listener. Each process served
  10,000 warmup and 20,000 measured three-byte GETs with `Connection: close`.
  We required 20,000 measured redials, checked four established peers
  at the barrier and sampled again after at least 250 ms with no peers.
  All six build orders ran per runtime, alternating runtime order.
- The closed-loop [driver](../../../../../scale/main.go) times exchange
  through response validation. p50 and p99 exclude waiting for a
  connection, close and redial. Throughput includes redials. The outer
  process CPU windows include the driver's sort and output. The outer
  elapsed window exceeded driver time by at most 0.41%.
- Server CPUs 0–3 and driver CPU 4 shared a four-CPU cgroup quota.
  No measured window recorded throttling. [Calibration](calibration.json)
  distinguished one runnable worker from two competing on CPU 4.
  Process clocks cover all threads. Scheduler wait covers only matched
  threads and cannot measure an individual request's queueing delay.
  Thread churn and snapshot boundaries left up to 46.27% of server
  and 30.00% of client CPU unmatched in absolute terms.

## Reproduce

Run from the root on Linux x64 with CPUs 0–4 available, cgroup v2,
.NET SDK 11.0.101, runtime 11.0.1, Native AOT prerequisites including
g++, Go 1.27.5 and the repository toolchain. Use server GC with no GC
overrides. The [build](build.sh) exports 3623a499 and checks the optimized
native compiler inputs against the corresponding JIT library. Keep
timing separate from other work. Use `python tools/netns.py` for
listener checks where available. This host used the loopback port lock.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=4
umask 077
ulimit -c 0
d=bench/deployment/footprint/after_drain/handoff/split
m=bench.deployment.footprint.after_drain.handoff.split

# Replay the checked-in captures without starting a listener.
bash scripts/ci/vigil.sh
python -B -m "$m.report"
python -B -m "$m.gc_probe" --replay
python -B -m unittest "$m.test_report"

# Fresh runs in disposable exports.
work=$(mktemp -d)
root=$work/pair
bash "$d/build.sh" "$root"
taskset -c 4 python -B -m bench.csharp.cpu.runnable.calibrate > "$root/calibration.json"
taskset -c 0-3 python -B -m "$m.capture" "$root"
taskset -c 0-3 python -B -m "$m.native_check" "$root"
taskset -c 0-3 python -B -m "$m.store_check" "$root"
python -B -m "$m.report" "$root"
bash "$d/build.sh" "$work/probes" --counters
taskset -c 0-3 python -B -m "$m.gc_probe" "$root" "$work/probes"
python -B -m "$m.gc_probe" --replay "$root"
```

Reviewer `admission_gap_reviewer` independently checked the nine
ordinary build digests, computed paired effects and replayed the
native recovery observations from [0be2a9d2](https://github.com/davidfowl/wirelab/commit/0be2a9d2).
