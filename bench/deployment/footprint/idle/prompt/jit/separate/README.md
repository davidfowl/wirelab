# Does the first group still cost more on separate CPUs?

[Issue 296](https://github.com/davidfowl/wirelab/issues/296) · [Timed groups](trials.jsonl) · [Idle checks](idle.jsonl) · [Replay](../report.py)

**No. The first group used 18.36% less server CPU in this run.**
It used 1.58% more with [shared placement](../). With separate CPU
pairs the shipping reader used less CPU over all three groups in each
of the six batches. One batch cost more for the later groups alone.
The comparison includes the zero-byte wait, release and reuse of
pooled buffers together.

| Groups | Shared total | Separate total | Separate total after dropping any one batch |
| --- | ---: | ---: | ---: |
| All | −1.05% | −12.33% | −13.88% to −10.88% |
| First | +1.58% | −18.36% | −20.40% to −15.63% |
| Second and third | −3.15% | −7.08% | −9.65% to −4.79% |

All 5,184,000 timed GETs passed. The table shows pooled process CPU
per GET, median throughput, median group p99 in ms and median process
PSS in MiB across 18 groups per reader. Each group used 1,000 sockets.
The two direct rows are launches of the same build. The shipping
release p99 still lies between the two controls.

| Reader | Server µs | Driver µs | GET/s | Release | Dispatch | Exchange | Open | Closed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Direct | 20.76 | 16.61 | 74,168 | 28.87 | 12.15 | 21.60 | 94.57 | 96.85 |
| Shipping | 18.35 | 14.48 | 84,286 | 28.73 | 10.61 | 18.98 | 77.57 | 77.68 |
| Direct again | 21.11 | 16.36 | 71,340 | 27.60 | 12.00 | 21.24 | 96.65 | 98.25 |

The all-group median paired CPU change was −12.41%. Cgroup throttle
counters did not increase during the 54 measured intervals. In the
later groups alone, shipping release p99 was 27.27 ms against 26.38
and 25.12 ms. CPU savings did not guarantee lower tail latency.

In separate idle launches all 36,000 GETs passed. Median PSS between
GETs was 40.56 MiB for shipping against 69.01 and 63.45 MiB. The three
medians before opening the sockets were within 0.05 MiB of each other.

## What does this control?

The [shared CPU trial](../) and this trial used the same [binaries](../builds.json),
.NET 11.0.1 runtime, Linux x64 host, four-CPU quota, six launch orders
and one warmup GET per connection. [Placement](../placement.py) starts
the server on CPUs 0–1, Go driver on 2–3 and Python observer on 4.
Each process inherits its mask before it starts work. For every timed
group we recorded the union of the allowed CPUs over live threads
just before and after the CPU clocks. The Go driver remains alive until
the observer reads the trace. The separate idle runs use the Python
observer as their client.

This changes the CPU count visible to each runtime as well as where
it can run. It may change GC and thread scheduling. Affinity does
not reserve a CPU, continuously monitor execution, or measure how
long a thread was runnable. Cgroup throttles include the whole group.
Keep both trials. Neither identifies a cause for the difference.

## Can one batch carry the overall result?

[Lean](../Sensitivity.lean) checks all six ways of omitting one batch
for each of the three groups of results. For pooled CPU let N be
twice the sum for shipping and D the sum of both controls. For a batch
contributing n and d, removing it leaves shipping no more expensive
exactly when N + d ≤ D + n. The theorem covers every split of any
list into a prefix, one item and a suffix. [Python](../report.py)
instead drops one row at a time and recomputes the ratios. The check
requires agreement on the measured counters. It assumes equal work
and correct observations. It gives no statistical confidence interval.

The original combined test still requires both total and median paired
CPU to stay at or below the controls. The omission test is a diagnostic.
Replay both archives from the repository root with the tools from
the [shared run](../#how-to-check-the-result) installed.

```bash
source env.sh
m=bench.deployment.footprint.idle.prompt.jit
python -B -m unittest "$m.test_report"
python -B -m "$m.report"
python -B -m "$m.report" --separate
```

For fresh runs use the same machine with CPUs 0–4 and a 400,000 µs
quota per 100,000 µs. Build once, then hard-link those files into
a fresh directory on the same filesystem. Add `--require-cpu` to
either report to return a failing exit status for a combined miss.

```bash
set -e
unset DOTNET_PROCESSOR_COUNT GOMAXPROCS
d=bench/deployment/footprint/idle/prompt/jit
out=$(mktemp -d)
mkdir "$out/shared" "$out/separate"
bash "$d/build.sh" "$out/shared"
dotnet build verification/inspect -c Release --disable-build-servers
cp -al "$out/shared"/{direct,shipping} "$out/separate/"
taskset -c 0-4 python -B -m "$m.capture" "$out/shared"
taskset -c 0-4 python -B -m "$m.capture" "$out/separate" --separate
cmp "$out/shared/builds.json" "$out/separate/builds.json"
python -B -m "$m.report" "$out/shared"
python -B -m "$m.report" "$out/separate" --separate
```
