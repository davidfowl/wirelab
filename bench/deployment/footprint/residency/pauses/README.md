# Did a GC suspension coincide with the first missed deadline?

**Only once in 16 first misses.** In 12 diagnostic Native AOT launches,
the other 15 had no recorded server GC suspension anywhere from the
scheduled start through the last checked reply. This held for every
possible start time within the measured clock bounds. In the same runs,
70 on-time waves definitely overlapped a suspension. Overlap alone
cannot tell us why a request was late.
The [next measurement](../progress/) separates client dispatch, handler
entry and reply validation on the same waves.

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Measurements](trials.jsonl) · [Replay](report.py) · [Ordinary builds](../limit/)

## How a 15 ms wave missed a 50 ms deadline

The driver schedules 1,000 GETs every 50 ms. It waits for the last
reply of the previous wave before releasing the next one.
In [round two with a 32 MiB budget](../../../../../spec/vigil/traces/pacing.trace),
wave 80 was still running when wave 81 was due.

```text
  0.00 ms   wave 80 due
 50.00 ms   wave 81 due
100.00 ms   wave 81 deadline
119.29 ms   last reply of wave 80 checked
119.32 ms   wave 81 released
134.35 ms   last reply of wave 81 checked
```

Wave 81 took 15.03 ms from release and 84.35 ms from its scheduled
start. Of 30 misses, **14 disappear** if we restart the clock at release.

The [Vigil model](../../../../../spec/vigil/pacing.vigil) explores two
processes with a 1 ms tick, a 1 s wait guard and five scenarios. It checks
ordering, completion and deadlines for two adjacent waves. Moving the
target to a late release hides the second miss and breaks the fixed
deadline. At e5d8315e an independent reviewer showed that a standalone
trace with a 25 ms target and 30 ms release passed the upper bound.
The [projection](pacing.py) checks the exact grid independently. After
[#372](https://github.com/davidfowl/wirelab/issues/372) Vigil also
requires exactly 50 ms between targets. Its new early-target mutant
and the [grid test](test_report.py) guard both paths.
Vigil judged all 1,140 adjacent pairs in nanoseconds. The recorded marks
cover the driver. They cannot locate a delay in a server thread.

## What the runtime recorded

A first miss follows a wave that finished by the current scheduled start,
or opens a run. A continued miss follows a late wave. The table counts
waves from **scheduled start** through last check, including driver lag.

| Outcome | Certain overlap | Possible only | No overlap |
| --- | ---: | ---: | ---: |
| First miss | 1 | 0 | 15 |
| Continued miss | 1 | 1 | 12 |
| On time | 70 | 11 | 1,041 |

We repeated the comparison starting at release. The first misses stayed
the same. A certain overlap requires one particular suspension to intersect
the wave for every allowed clock offset. Possible means some intersection
exists and no single suspension meets that stronger test.

The parent records time before sending `go` and after receiving `done`.
Subtracting the driver's duration from the latter gives the latest
possible origin. The earliest is the former. The bounds were 2.94–16.35 ms
apart. [Lean](Overlap.lean) proves the classification for two nonempty,
half-open intervals at integer nanosecond resolution. We replayed 15,552
comparisons and [1,152 wave decisions](../../first_fill/paced/Waves.lean).

The [reader](Reader/Program.cs) pairs suspension start with restart end
for GC and GC preparation. This window includes coordination. It can
overstate the time all threads stopped. We require zero reported event
loss, 1 GHz timestamps and agreement with per-generation collection
counts during traffic. After the final sweep and drain, two induced
full collections must each fall inside the parent calibration window
([runtime reason 17](https://github.com/dotnet/runtime/blob/v11.0.1/src/coreclr/gc/gc.h#L80)).
We assume Linux monotonic time, Go elapsed time and EventPipe ticks
advance together. The controls cannot establish zero drift or detect
every missing event. Only relative timings and summaries are retained.

As a sensitivity check we let each trace shift by any constant amount
that still puts both forced suspensions inside the calibration window.
The same 15 first misses remained clear of all recorded suspensions by
at least 1.27 ms. A varying offset could escape this check.

All 1,176,000 GETs passed, including warmup and final sweeps. Each fresh
process served 96 measured waves over 1,000 persistent connections to
the same 1 KiB value. Six pairs alternated order. The driver and managed
library hashes match the prior study. The diagnostic executable enables
EventSource support, and the blocking collector shares CPUs 0–3 with
the server. The driver uses CPU 4. No throttled periods were recorded.
Stock missed 19 waves, 11 in its last launch alone. The limited server
missed 11. These runs cannot explain away the **59.87% paired scheduled
p99 regression** in the [ordinary persistent runs](../limit/).

## Reproduce

From the repository root with Blood and Lean on the path, replay the
archive without collecting traces. The Vigil suite includes three pairs.

```bash
set -eu
source env.sh
m=bench.deployment.footprint.residency.pauses
bash scripts/ci/vigil.sh
python -B -m "$m.report"
python -B -m "$m.pacing"
python -B -m unittest "$m.test_report"
```

For fresh measurements use the [Linux setup](../#reproduce) and
`dotnet-trace` 11.0.756701. Here namespace creation was denied, so we
reserved loopback port 28739 exclusively and omitted the namespace wrapper.

```bash
umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
d=bench/deployment/footprint
c=$d/residency/pauses
pair=$(mktemp -d)
out=$(mktemp -d)
bash "$d/idle/retry/build.sh" "$pair" common
bash "$c/build.sh" "$pair" "$out/build"
dotnet build "$c/Reader/Reader.csproj" -c Release --disable-build-servers -o "$out/reader"
python tools/netns.py taskset -c 0-3 python -B -m "$m.capture" "$out" "$out/trials.jsonl"
python -B -m "$m.report" "$out/trials.jsonl" "$out"
```
