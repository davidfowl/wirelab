# What does a task board read cost?

[Experiment plan](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8144991186) · [ordinary runs](confirm.jsonl) · [allocation probes](probe.jsonl)

**A third fewer bytes allocated per GET and about 39% less resident
memory.** At 1,000 senders the cached build missed two p99 limits.
Keep the sample as it is. This run compares two application designs.
It leaves the [nginx target](https://github.com/davidfowl/wirelab/issues/296)
open.

## Did the savings survive connection turnover?

Each column shows medians over six rounds. Each round uses a different
order of the original board, the experiment and the original binary
again. The paired change compares each experiment to the mean of the
two original runs in its round, then takes the median of six changes.
It can differ from a comparison of column medians.

| Senders | Measure | Original | Cached | Original again | Paired change |
| ---: | --- | ---: | ---: | ---: | ---: |
| 4 | Final open PSS MiB | 33.816 | 20.586 | 33.785 | −38.94% |
| 4 | Empty PSS MiB | 33.826 | 20.723 | 33.812 | −38.62% |
| 4 | Whole server CPU µs/GET | 20.869 | 20.393 | 23.603 | −1.37% |
| 4 | Final GET/s | 20,828 | 20,873 | 20,830 | +0.257% |
| 4 | Final scheduled p99 ms | 32.824 | 39.781 | 63.104 | −43.54% |
| 1,000 | Final open PSS MiB | 33.990 | 20.648 | 34.006 | −39.95% |
| 1,000 | Empty PSS MiB | 33.994 | 20.881 | 34.010 | −39.12% |
| 1,000 | Whole server CPU µs/GET | 25.086 | 20.203 | 23.385 | −11.76% |
| 1,000 | Final GET/s | 20,898 | 20,877 | 20,877 | +0.003% |
| 1,000 | Final scheduled p99 ms | 40.153 | 68.742 | 31.216 | **+48.45%** |

The [original gates](../budget26/factors/#what-passed-the-first-comparison)
require lower proportional resident memory (PSS) than both controls
in every round, with 1,000 sockets open after two replacements and again
at least 250 ms after draining. All 12 pairs passed both. PSS excludes
kernel socket memory. Paired median CPU and latency must not rise and
rate must not fall. Four senders passed. With 1,000 senders, p99 from
release rose **28.35%** and p99 from scheduled time rose **48.45%**.
The 50 ms pace limits offered load. These rates do not measure capacity.

Separate instrumented processes ran twice in opposite orders at each
width. Across 48,000 timed GETs per process, the increase in allocated
bytes from warmup to the end of each timed group summed to 666–669 B/GET
on the original and 442–446 on the experiment. These estimates include
counter and background work. The original ended with 5/1/0 Gen 0/1/2
collections and the experiment with 4/1/0. Last reported GC commitment
fell from 31.68–32.43 to 16.37–17.49 MiB, yet the final
`GC.GetTotalMemory(false)` estimate **rose** from 10.71–11.13 to
15.14–15.54 MiB. Uncollected garbage can count toward that estimate.
The measurements cannot isolate live object sizes.

## Where were the late requests?

Each row covers 288,000 timed GETs. The driver recorded each request's
state at its original 50 ms deadline, including any delay inherited from
a previous wave. Waiting includes receiving and checking the reply.

| Senders | Build | Late | Before write | Writing | Waiting |
| ---: | --- | ---: | ---: | ---: | ---: |
| 4 | Original | 7,711 | 7,692 | 0 | 19 |
| 4 | Cached | 5,795 | 5,757 | 1 | 37 |
| 4 | Original again | 13,058 | 13,030 | 1 | 27 |
| 1,000 | Original | 7,564 | 5,121 | 2 | 2,441 |
| 1,000 | Cached | 10,925 | 5,328 | 5 | 5,592 |
| 1,000 | Original again | 13,018 | 7,288 | 1 | 5,729 |

With 1,000 senders the cached build's paired final dispatch p99 rose
40.25% while write-to-checked p99 fell 31.19%. The percentiles can
describe different requests. Even identical controls differed by up to
117% of their mean on scheduled p99. No ordinary group recorded quota
throttling. The client trace cannot identify a server stall. Repeat with
separate CPU budgets for the driver and server before attributing the
latency change. Keep the original misses in that comparison.

All 1,944,000 ordinary GETs passed response checks, including 1,728,000
timed GETs. Eight probes added 432,000 GETs. Across both sets, Lean
replayed 2,112 wave decisions and 132 group miss counts.
[Vigil](../../../../vigil/models/pacing.vigil) judged 1,980 adjacent
wave pairs against the original schedule and completion barrier. A
late wave can satisfy this rule. [TaskBoard.lean](../../../../examples/apps/TaskBoard.lean)
models revision decisions. Neither check proves the safety of sharing a
response across concurrent readers.

## What changed?

The [board](../../../../examples/apps/csharp/TaskBoard.cs) already keeps
the task bytes and ETag together. A GET builds another response and list
of fields for that same revision. The [experiment](cache.patch) builds
the 200 and 304 responses once under the PUT lock and indexes the request
headers. These two changes were measured together. All four .NET 11
Native AOT builds used the same HTTP library input and server GC settings.

The app can hold nine current revisions. In-flight readers can keep older
ones alive. A writer now pays for two responses even if nobody reads the
task. Sharing them depends on the app and server leaving the fields and
backing bytes untouched. The mutable API cannot enforce this. The
experiment stays outside the sample and library.

## What did we exercise?

Each process creates one 1 KiB task with a conditional PUT. Each of three
successive groups opens 1,000 connections, warms each once and runs 16
waves of 1,000 GETs at 50 ms intervals. Each socket serves a final reuse
GET before the group drains. The driver checks the 200, length, content
type, exact ETag and all 1,024 bytes. It cannot silently reconnect. This
is a hot read with no intervening edits. The whole server CPU clock covers
the three groups including setup, reuse and close, after the PUT.

Separately, [acceptance checks](check.py) cover concurrent edits, deletion,
recreation and the job monitor on all four builds. Replacing `old` with
`new` preserves length. On the same socket a stale tag must return the
new bytes and tag, the current tag must return 304 and HEAD must describe
the new representation without sending it.

## Reproduce

From the repository root on Linux x64 with Blood and Lean available.
Use SDK 11.0.101, runtime 11.0.1 and Go 1.27.5. The server ran on CPUs
0–3, the driver on CPU 4 with one Go execution slot, sharing four CPUs
of quota. The namespace launcher was unavailable so these loopback runs
used the repository port lock. [Build](build.sh) extracts
`94f36137c2de2d5926f0dd1ca7884e75f82a370e`, sets the connection limit
to 1,024 on both apps and checks the compiler input paths. The report
pins the managed inputs and checks fresh runs against their own client
and executable hashes. The `Store` launch name links to `Apps` for
compatibility with the [turnover runner](../budget26/factors/run.py).

```bash
set -e
source env.sh
m=bench.deployment.footprint.board
d=bench/deployment/footprint/board
bash scripts/ci/vigil.sh
lean -DwarningAsError=true examples/apps/TaskBoard.lean
python -B -m "$m.report"
python -B -m unittest "$m.test_report"

umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
out=$(mktemp -d)
for arm in stock cached; do
    for kind in ordinary probe; do
        bash "$d/build.sh" "$out" "$arm" "$kind"
    done
done
bash "$d/client.sh" "$out"
taskset -c 0-3 python -B -m "$m.check" "$out"
taskset -c 0-3 python -B -m "$m.capture" "$out" probe
taskset -c 0-3 python -B -m "$m.capture" "$out" confirm
python -B -m "$m.report" "$out"
```
