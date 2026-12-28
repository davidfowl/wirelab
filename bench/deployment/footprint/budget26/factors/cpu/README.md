# What ran during the first missed deadline?

[#296](https://github.com/davidfowl/wirelab/issues/296) ·
[Plan](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8143107105) ·
[Measurements](trials.jsonl) · [Earlier GC check](../progress/)

**In 15 of 16 first misses, the sender's runnable wait rose above its
prompt-wave median.** We compared the lowest possible increase in that counter
with the highest possible median for prompt waves on the same sockets.
Server process CPU rose by the same test in 12 of 16. Both sides deserve
attention. The data cannot assign blame to either one.

Each wave has 50 ms from its scheduled target to check 1,000 replies.
A first miss starts without a prior overrun. A prompt wave starts without
one and finishes on time. Here are the bounds on median counter movement
over the full 50 ms, pooled across builds. All 53 incomplete windows
remain in the calculation with zero as the lower bound and no finite
upper bound.

| Counter, ms | 820 prompt waves | 16 first misses | 13 inherited misses |
| --- | ---: | ---: | ---: |
| Server process CPU | 11.69–14.34 | 31.17–42.72 | 25.40–46.50 |
| Sender process CPU | 13.60–15.91 | 35.95–50.72 | 33.20–58.77 |
| Sender runnable wait | 1.41–2.71 | 15.61–21.67 | 4.95–15.53 |
| Server runnable wait | 2.41–3.37 | 3.26–7.26 | 7.92–11.38 |

The remaining 15 waves recovered from an overrun. These are bounds on
counter changes in this sample, not confidence intervals. Thread waits
can overlap and the kernel can charge an earlier wait when a thread
finally runs. Process CPU sums all threads. The observer reads the
process clocks and [Linux thread scheduling counters](https://docs.kernel.org/scheduler/sched-stats.html)
separately. Neither includes a breakdown by request.

**Server thread coverage is weak.** We retain only warmed threads with
the same identity and name at both ends and monotone counters throughout.
Their summed execution time covered 10–100% of server process CPU
(median 48%) and at least 99.39% of sender CPU per group. The process
clock still includes new and renamed threads. Do not add runnable wait
to process CPU to compute latency.

## Why we kept the original result

We used the exact ordinary Native AOT binaries and Go driver from
[confirmation](../confirm.jsonl), including two identical stock controls,
in all six orders. The sender ran on CPU 4. Server and observer shared
CPUs 0–3. All 864,000 timed GETs and 108,000 warmup and reuse GETs passed
reply checks. No cgroup throttling was recorded.

| Build | Previous late waves | First misses here | Inherited here | Late GETs here |
| --- | ---: | ---: | ---: | ---: |
| Stock | 9 | 6 | 4 | 8,989 |
| Candidate (library2) | 19 | 3 | 4 | 6,987 |
| Stock repeat | 10 | 7 | 5 | 11,009 |

The observer used a median 29.42 ms CPU per group. The candidate's
late wave count moved from 19 to 7. The observer and machine conditions
changed between studies. Keep the [ordinary CPU and p99 failures](../#did-the-apparent-improvement-repeat).
The next experiment should vary sender CPU capacity while keeping server
capacity fixed and repeat with the observer off.

## Where the bounds come from

[Capture](capture.py) reads both processes after warmup and before
signalling go, polls with a 4 ms timeout and reads once more after done.
Each scan stores start and end, then process CPU, matched execution and
matched wait for server and sender, all relative nanoseconds. The origin
of each fresh Go clock lies between go and done minus the driver's
elapsed time. We assume common clock rates. The widest origin bracket
was 20.13 ms and the longest gap between scans was 82.32 ms.

[Replay](report.py) takes two scans entirely inside every possible
placement of a wave's budget and two enclosing all placements. A single
inner scan gives zero as the lower bound. This happened on the first
stock repeat, group 1, wave 3. Its sender wait increased by at most
0.84 ms despite 989 late GETs. In 51 prompt and two recovered waves the
driver finished before an outer sample was available. The report keeps
them unknown. Even with those unknowns the median bounds for both
process clocks and sender wait are disjoint between prompt and first
misses. The within-group median comparison is exploratory.

[Lean](Window.lean) proves enclosure for a monotone counter with a
shared unknown offset. The replay checked 4,866 pairs of bounds, six
per complete window, plus 864 pacing decisions. Vigil judged 810
adjacent wave pairs, including the expected failures. It checks
pacing. Neither verifier establishes kernel accounting accuracy or
causation.

## Reproduce

Start at the repository root with the [parent prerequisites](../#reproduce).
The first block replays the archive. The second takes a fresh measurement
on Linux with five available CPUs. This run used the shared loopback port
lock because a private network namespace was unavailable.

```bash
set -e
source env.sh
m=bench.deployment.footprint.budget26.factors.cpu
bash scripts/ci/vigil.sh
python -B -m unittest "$m.test_report"
python -B -m "$m.report"
```

```bash
umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
d=bench/deployment/footprint
out=$(mktemp -d)
bash "$d/first_fill/writer/growth/client.sh" "$out"
for arm in stock projected library combined; do
    bash "$d/budget26/build.sh" "$out" "$arm"
done
taskset -c 0-3 python -B -m bench.csharp.cpu.runnable.calibrate > "$out/calibration.json"
taskset -c 0-3 python -B -m "$m.capture" "$out" "$out/trials.jsonl"
python -B -m "$m.report" "$out/trials.jsonl" "$out"
```

The [calibration](calibration.json) compares one busy worker with two
on one CPU. Both competitors must record a wait fraction at least ten
percentage points above the solo worker. It tests the counter signal
independently of HTTP.
