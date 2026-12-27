# What if the returning worker is late?

Expected before measurement for [#303](https://github.com/davidfowl/wirelab/issues/303).
Keep the [§661 FIFO](../drain_budget/), confirmed handovers, per-owner
deadlines and final read. Keep all local tests. Every returning owner
gets a verified reply, announced close and EOF within one second.
Every new connection gets a verified reply in strictly less than
one second from connect attempt and must answer another GET.
[RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)
describes the announcement. The timing targets are ours.

After the first of seven held owners hands off the watch, delay only
that worker by 35 ms before service. Its seat should be absent.
The old 10 ms marker can expire before the previous worker publishes.
Predict that the next held return can overtake it. Expect a watcher
that still checks the seat until the common cutoff to prevent that
early release. Revisit at most 10 ms later, never extending the cutoff.
Keep the original no-wait cases including a vacancy, stop and handback.
This cannot guarantee that a worker returns or that all deadlines hold.

Compare traced and ordinary builds with the same intervention and
without it. Link the release, worker, drain, vacancy and next admission
to the client clocks on each traced run. No change to shipping sources.

## The second worker overtook the first

All four delayed traces of the earlier FIFO had the same ordering.
The next worker started **15–27 ms before** the stalled worker.
Under the [revised marker](build.py) the next worker started
**100–103 ms after** it in all four. A join still cannot postpone the
750 ms cutoff from the first held report. The revision only changes
how long an empty predecessor seat remains relevant. While pending,
poll again within 10 ms or at the existing cutoff, whichever is
earlier. An ordinary put-back need not wake the watcher.

The [two](fifo_delay-pilot.jsonl) [pilots](fence_delay-pilot.jsonl)
show the mechanism. Milliseconds after the first refresh reply, on
different executions with the same worker hold. The compiler was
active on the client CPU during these pilots. Keep them separate.

| Event | FIFO | Revised |
|---|---:|---:|
| First held report dispatched | 220.70 | 222.73 |
| First worker starts hold | 221.05 | 222.74 |
| First worker ends hold | 256.25 | 257.94 |
| First worker starts service | 256.27 | 257.96 |
| Second report dispatched | 230.79 | 358.44 |
| Final arrival verified, from its own connect | 1,252.4 | 953.7 |

In the first pilot, owner three took the claim before owner two ran.
Owner two kept its connection. The last drain freed a place at
837.85 ms. After the 400 ms guard a positive queue observation and
confirmation led to retirement at 1,288.36 ms. That was newcomer
one, occupying the same place as the first departed owner but with
a different birth timestamp. Newcomer eight was admitted only then.
In the second pilot the first held owner's drain ended at 358.36 ms
before the successor dispatch. All eight newcomers reused.

## Why this still cannot ship

The [forward run](events.jsonl) caught a **different** overlap on the
revised watcher. The 35.23 ms hold no longer let the second worker
overtake. But the common cutoff at 882.416 ms let the final held owner
pop without a grant at 884.822 ms. Its worker started at 887.147 ms.
The preceding drain was due at 894.068 ms and finished at 900.499 ms.
The last owner kept its connection. Newcomer one was retired at
1,351.155 ms. Newcomer eight waited at least 1,333.6 ms for the first
byte and 1,335.8 ms for verification, both from its own connect.
This is the cutoff escape admitted by the [model](model/).

The [reverse](backwards.jsonl) passed all eight revised bursts. Each
table row combines four bursts in both orders with 32 owners and
32 arrivals. All use [independent writers](../drain_dispatch/writers.py).
Delay is the worker hold, distinct from the existing optional 15 ms
shift of owner five's send. Times are maxima in ms.

| Events | Delay | Marker | Announced | Reused | Late arrivals | Arrival | Owner | Send lag |
|---|---|---|---:|---:|---:|---:|---:|---:|
| No | No | 10 ms | 30 | 30 | 2 | 1295.02 | 628.85 | 7.74 |
| No | No | To cutoff | 31 | 31 | 1 | 1407.87 | 678.09 | 2.07 |
| No | Yes | 10 ms | 27 | 28 | 5 | 1427.57 | 539.77 | 0.55 |
| No | Yes | To cutoff | 32 | 32 | 0 | 955.85 | 665.19 | 0.30 |
| Yes | No | 10 ms | 30 | 30 | 2 | 1217.06 | 636.30 | 0.48 |
| Yes | No | To cutoff | 32 | 32 | 0 | 933.94 | 652.94 | 33.75 |
| Yes | Yes | 10 ms | 27 | 28 | 5 | 1334.44 | 596.15 | 1.13 |
| Yes | Yes | To cutoff | 31 | 31 | 1 | 1335.80 | 727.51 | 1.65 |

The unmodified schedule without diagnostics still had a 1,407.87 ms
miss and a lost reuse. No event trace exists for that burst. We cannot
attribute it to the cutoff. In the opposite direction, no hold was
necessary for two retirements on the earlier watch in reverse. Time
between dispatch and publication matters even if the workers enter
service in order. Next distinguish time spent responding from time
to put the seat back under a full table. Keep the original limits.

Median server / client CPU ms per diagnostic burst, then server PSS
KiB before / after. Both process clocks include setup from the first
connect through reuse and cleanup. The diagnostic listener emits
events and looks up peer ports. The client peeks at the first byte.
No ranking of normal server cost follows from these samples.

| Marker | Hold | CPU | PSS |
|---|---|---:|---:|
| 10 ms | No | 63.35 / 90.98 | 1877 / 2085 |
| To cutoff | No | 25.13 / 35.63 | 1876 / 2083 |
| 10 ms | Yes | 59.88 / 57.87 | 1884 / 2085 |
| To cutoff | Yes | 48.33 / 64.31 | 1882 / 2070 |

The [serial](first.jsonl) and [reverse](reverse.jsonl) comparisons
retain the rearm baseline. It missed nine arrivals with held clients
and one prompt-close burst lost reuse. The revised watcher passed all
eight serial bursts, but held sends could start 559.68 ms late.
All 36 [matrix](matrix.jsonl) and [reverse](back.jsonl) rows passed,
as did the [one-waiter, idle, crowded, full and paired](controls.jsonl)
checks, [pauses](paused.jsonl.gz) and [pipeline controls](gap.jsonl).
These are native examples. Public adapter qualification remains open.

## Connecting the evidence

[Capture](capture.py) uses the §661 independent writers and socket
timestamps. A port match assigns each successful accept to a client
index. Only the index is stored in the event log. Subtract `epoch`
from the listener's monotonic timestamps to compare with the client.
Both run on one Linux host. The first-byte bounds assume the wall
clock offset is within the measured brackets. Neither a first byte
nor a verified reply identifies a worker by itself.

[Replay](replay.py) joins by place and birth clock. The readiness
probe is index −1, owners 0–7, arrivals 8–15. Events from different
workers can interleave. The watch alone mutates its held stack.

| Events | Observation |
|---|---|
| A, W, V | Accept, first worker, returning visit with request count |
| J, G, P | Join, grant decision and pop. G records the earlier clock sample. P records whether there was a grant |
| S | Before and after the inserted worker delay |
| C, D | Close initiated before put-back, drain expiry and vacancy. C alone cannot establish publication |
| N, T, R | Positive notice, confirmation and retirement with the last readiness check intact |

A false pending flag can mean the deadline expired without a lookup.
A vacancy permits a grant even with a missing seat. The trace does
not count unsuccessful looks. Reusing a place can defeat the seat
hint. An ordinary build attempts the poll delay. Only traced runs
check the 35 ms lower bound and identify the affected held worker.
The slot test targets the first pop of a full group in this workload.
A different workload might fill the group again.

[Lean](Revisit.lean) bounds a requested wake given a live cutoff
that fits u64. It proves the full, running listener cannot grant
while the predecessor is absent and its marker covers the remaining
group time. This assumes that the sampled state describes the seat
of interest. The [native bridge](bridge.py) checked 18 compiled
helper decisions including near the u64 limit. Removing clipping
there changed six. The caller independently clips the wait, so that
mutation alone need not delay a real poll. The [TLC control](model/)
removes the effective clamp. Codex `blood_progress` supplied the
model and Codex `root` reproduced its 3,636 states and four controls.
The §656 and §661 models reproduced 1,264 and 5,760 states.
None bounds elapsed scheduling time or establishes native fairness.

## Reproduce

Linux x86-64, pinned Blood 0.0.19, Lean 4.19, Python 3.12 and TLC
2.19. Use a full checkout with history. The Blood sources and example
at 9eb7bbdd matched 61043212. We reused the exact rearm and FIFO
binaries from the prior comparisons. [Build](build.py) created the
[other seven binaries](hashes) with no compiler overrides. The first
check refused untyped integer flags in the diagnostic. With explicit
u64 flags all checks, lint (unused effect advice) and builds completed.

Codex `blood_progress` independently ran the three reverse modes
from a separate archive of 9ad55844. Same host and binaries. Both
main event captures and both serial orders exited 1. The earlier
FIFO pilot also exited 1. Replay retains all 18 failures including
the pilot. [Mutation checks](test_events.py) preserve the distinction
between an early worker, a cutoff pop, a wrong generation and a short
hold. No performance comparison with a production reference here.

```bash
source env.sh
export TMPDIR=$(mktemp -d)
export TLC_JAR=/path/to/tla2tools.jar
m=bench.blood.drain_events
python -B -m "$m.bridge"
python -B -m "$m.model.model"
python -B -m bench.blood.drain_dispatch.model.model
python -B -m bench.blood.drain_budget.model.model
python -B -m unittest "$m.test_events" bench.blood.drain_budget.test_budget bench.blood.drain_dispatch.test_dispatch
python -B -m "$m.replay"
```

For fresh samples, follow [§661](../drain_budget/#reproduce) to build
the rearm and FIFO binaries at `$bin`. Run each mode separately and
save its stdout and exit status, including failures. This host denied
network namespaces. We omitted the namespace launcher, took the shared
timing lock and pinned the client to CPU 0 and listener to CPU 1 on
the eight-owner tests. Outcomes can differ.

```bash
python -B -m "$m.build" "$bin"
for mode in fifo_delay fence_delay events first controls matrix gap paused backwards reverse back; do
    flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py python -B -m "$m.capture" "$bin" "$mode"
done
```
