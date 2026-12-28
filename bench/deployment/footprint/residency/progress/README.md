# Where had the wave reached after 50 ms?

**22,414 of 34,910 late GETs had yet to begin their client write.**
All 1,176,000 replies passed validation. The deadline still matters.
It covers the whole path from scheduled start to checked reply, including
time waiting for the previous wave. We cannot charge that entire delay
to the HTTP library.

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Measurements](trials.jsonl) · [Replay](report.py) · [GC timing](../pauses/)

The driver schedules 1,000 persistent GETs of a 1 KiB value every 50 ms
and waits for all checks before the next release. Each fresh process
served one warmup, 96 timed waves and one final sweep per connection.
Of the 1,152 timed waves, 1,114 finished on time. The other 38 split
as follows. A first miss has no preceding overrun. A continued miss
inherits some delay from the previous wave.

| State at deadline | First miss | Continued miss | Total |
| --- | ---: | ---: | ---: |
| At least one client had yet to start writing | 12 | 18 | 30 |
| Every write had started, some handlers had yet to enter | 0 | 1 | 1 |
| Every handler had entered, some replies remained unchecked | 7 | 0 | 7 |
| Clock bounds allow either of the last two outcomes | 0 | 0 | 0 |

In **15 waves no client had started writing**. Conversely, between
12,315 and 12,319 late GETs had already reached the application.
The remaining 177–181 were between write start and handler entry.
Those counts include work waiting in either runtime or the kernel.
A write start is the timestamp just before calling Go's Write.
The server can see the request before that call returns.

## Two very different misses

Times in milliseconds from the scheduled start, using zero-based wave
numbers in the [Vigil examples](../../../../../spec/vigil/traces/wave_progress.trace).

| Round and wave | Released | Last write started | Last handler entered | Last reply checked |
| --- | ---: | ---: | ---: | ---: |
| 1 stock, wave 1 | 0.10 | 12.98 | 27.412–27.428 | 106.15 |
| 5 limited, wave 14 | 41.63 | 49.79 | 50.405–50.416 | 52.58 |

In the first case **999 replies were already checked** at 50 ms.
In the second, all 1,000 write calls had returned, 959 requests had
reached the application and **55 replies were checked**. The previous
wave took 91.62 ms. The late release left just 8.37 ms to do the work.
Each column is a milestone for the whole wave. Different clients may
finish last at each step.

## How do the clocks line up without a request ID?

The [diagnostic host](host.py) timestamps each GET at handler entry
with Stopwatch before calling the comparison application. It reserves
one slot per GET in a fixed array. It exports the array after drain.
The driver records the start and return of each write and the end of
reply validation. The parent timestamps the barriers before sending
`go` and after reading `done`. Subtracting driver duration gives an
initial upper bound on the driver origin relative to `go`.

For every rank in each wave, sort the three timestamp lists separately.
If the Go clock starts at offset `O` after the parent timestamps `go`, then

```text
writeStart[i] + O ≤ handlerEntry[i] ≤ checked[i] + O
handlerEntry[i] − checked[i] ≤ O ≤ handlerEntry[i] − writeStart[i]
```

[Lean](Bounds.lean) proves that sorting preserves these inequalities
given a common set of requests and causal order for each one. By the
time the tenth handler enters, at least ten writes must have started,
even if they arrived in a different order. We intersect all the bounds
within each launch. Initial widths of 3.02–29.30 ms narrowed to
10.45–45.33 µs. We assume a constant offset, Linux monotonic clocks
at the same rate, and one handler entry per checked request. These
assumptions and the recorded counters are outside the proof.

The [Vigil model](../../../../../spec/vigil/wave_progress.vigil)
checks seven scenarios with a 1 ms tick, one wave and a 50 ms period.
The reset mutant moves the scheduled start past release. [Replay](replay.py)
checks both extremes of the clock interval for each wave, 2,304 judgments
in nanoseconds. Lean independently classifies the maxima and agrees
with the count-based verdict on every wave. The [archive](trials.jsonl)
keeps relative summaries. Each progress row contains last write start,
last write return, last entry, the two rank bounds, then deadline counts
for started writes, returned writes, minimum and maximum entries and
checked replies. Times use nanoseconds. Raw per-peer events are discarded,
so replay cannot recompute the sorting or verify instrumentation.

A reviewer changed 999 checked replies to zero in a copy of wave 1.
Every Vigil judgment still matched. The last check was late either way.
The [regression test](test_report.py) now pins the five published totals
and the 999 count. This catches changes to those figures. It cannot
establish the accuracy of the original counts or detect every pair of
offsetting count changes.

## What does this change about the GC comparison?

Six alternating pairs reused the prior Go executable and managed HTTP
library, with matching hashes. Only the server in the limited arm got
the 32 MiB heap budget. CPU and p99 below are medians of six launches.

| Native AOT diagnostic | Late waves | Server µs/GET | Driver µs/GET | Scheduled p99 ms |
| --- | ---: | ---: | ---: | ---: |
| Stock | 28 | 14.31 | 19.01 | 91.81 |
| Limited | 10 | 12.88 | 17.44 | 76.35 |

The server used CPUs 0–3 and the Go driver CPU 4 on a shared host with
a four-CPU quota. No throttled period was recorded during timed work.
Diagnostic timestamping, shared counter contention and a 98,000-element
array affect the run. One stock launch accounts for half its misses.
Keep the [ordinary persistent p99 regression](../limit/) visible.
This diagnostic cannot select a GC default. To separate post-entry time
further we need observations of response writes and client reads.
The [paired reply measurement](../reply/) adds both observations.

## Reproduce

Use the [Linux setup](../#reproduce) with Blood and Lean. The first
commands replay the archive. For fresh runs reserve the CPUs above.
Network namespaces were unavailable here, so we omitted the wrapper
and used the repository lock on exclusive loopback port 28739.

```bash
set -eu
source env.sh
m=bench.deployment.footprint.residency.progress
bash scripts/ci/vigil.sh
python -B -m "$m.report"
python -B -m "$m.replay"
python -B -m unittest "$m.test_report"

umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
d=bench/deployment/footprint
pair=$(mktemp -d)
out=$(mktemp -d)
bash "$d/idle/retry/build.sh" "$pair" common
bash "$d/residency/progress/build.sh" "$pair" "$out/build"
python tools/netns.py taskset -c 0-3 python -B -m "$m.capture" "$out/build" "$out/trials.jsonl"
python -B -m "$m.report" "$out/trials.jsonl" "$out/build"
```
