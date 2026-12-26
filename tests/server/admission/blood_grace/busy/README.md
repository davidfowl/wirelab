# Does post-reply grace help when every client is busy?

In [#212](https://github.com/davidfowl/wirelab/issues/212) the
[mixed schedule](..) kept a returning peer by retiring a silent one.
Here all eight have verified a reply. There is no silent newcomer among
the incumbents to prefer. This comparison mainly exercises the longer
post-reply floor. It cannot isolate the ranking change.

**Keep the current library pending further qualification.** In 64 regular
launches the ranked candidate verified all 10,496 planned incumbent replies.
Stock saw six EOFs, preventing another 76 GETs from being attempted.
Every new waiter received a reply. Ranked took longer in 21 of 32 pairs,
including 12 of 16 whole-request pairs. A 450 ms pause still lost one
whole request under each policy.

## Results

Each row covers eight launches with 2,624 planned incumbent replies.
Wait is the median from starting the new client through its verified
response. Sleep and reply are medians of per-launch p99 samples for
client sleep overshoot and follow-up send attempt to verified response.
All times in the table are milliseconds. A split attempt starts the
suffix. The preceding write already included the next request's G.

| Build | GET | Policy | Verified | EOF | Unattempted | Wait | Sleep | Reply |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Ordinary | Whole | Stock | 2,573 | 3 | 48 | 1056.541 | 27.033 | 69.659 |
| Ordinary | Whole | Ranked | 2,624 | 0 | 0 | 1089.143 | 25.035 | 7.764 |
| Logged | Whole | Stock | 2,593 | 3 | 28 | 1049.157 | 13.340 | 30.514 |
| Logged | Whole | Ranked | 2,624 | 0 | 0 | 1170.354 | 17.692 | 48.520 |
| Ordinary | Split | Stock | 2,624 | 0 | 0 | 1064.028 | 6.334 | 6.365 |
| Ordinary | Split | Ranked | 2,624 | 0 | 0 | 1076.663 | 14.326 | 13.859 |
| Logged | Split | Stock | 2,624 | 0 | 0 | 1059.269 | 7.386 | 5.681 |
| Logged | Split | Ranked | 2,624 | 0 | 0 | 1090.854 | 31.143 | 15.517 |

The [paired report](report.py) separates placements, CPU for each process
and server peak RSS. Each cell has four pairs. Five of six regular losses
shared a CPU. For ordinary whole GETs the median within-pair change in
wait was +446.912 ms on one CPU and +12.208 ms on separate CPUs.
Stock waiters exceeded one second in 28/32 runs and ranked in 32/32.
The one-second admission target still applies to the separate silent
test. Busy incumbents may continue making progress until they finish.
A lost incumbent can admit a waiter earlier. Different amounts of work,
tracing overhead and shared-host scheduling preclude a speed comparison.

## What did the server see?

All logged launches had eight incumbents when the waiter started.
On regular split runs each policy observed all 2,560 leading bytes
before the corresponding suffix attempts. In regular whole launches
11, 22 and 54 the stock retirement log preceded the lost attempt by
16.596, 24.176 and 69.257 ms. In launch 11 the client gap was only
72.643 ms. The worker had already waited 49.699 ms when the client
verified the preceding response. The two intervals overlap.

In ordinary launches 24, 32 and 41 a retirement before the next attempt
was possible. There is no worker log to establish it. In launch 32
only 30.130 ms elapsed from verification to attempt, but the two send
attempts were 159.342 ms apart. The [Lean model](Flight.lean) makes
the distinction explicit. With a worker mark, both the waiter start
and the mark plus the floor must precede the attempt. Without a mark,
the previous attempt gives only a lower bound on the idle start.
Equality excludes strictly earlier retirement. These arithmetic claims
assume one monotonic clock and matching whole requests. They establish
neither queue occupancy nor the instant of kernel receipt.

The final four logged controls hold the first follow-up for 450 ms.
Each whole-request arm lost one and skipped 39. Both split arms finished
all 328 requests. These controls stay outside regular totals.

## Repeat from the repository root

The [runner](run.py) uses the unchanged [busy client](../../../../library/idle_slots.py)
and [#195 launcher](../../blood_busy/run.py). Each of eight clients sends
an initial GET and 40 follow-ups, requesting a 30 ms sleep after each
successful follow-up. The waiter starts after a requested 200 ms pause.
Four blocks alternate policy and workload order. CPU 0 hosts the client,
with the server on CPU 0 or 1. Select two CPUs in the available affinity
mask. The shared port lock was used because this host denies network
namespaces.

```sh
source env.sh
d=tests/server/admission/blood_grace/busy
m=tests.server.admission.blood_grace.busy
python -B -m unittest "$m.test_report"
lean "$d/Flight.lean"
python -B -m "$m.proof"
python -B -m "$m.report"
python -B -m "$m.run" ../busy-raw.jsonl --cpus 0 1
python -B -m "$m.report" ../busy-raw.jsonl --export ../busy-summary.jsonl
python -B -m "$m.proof" ../busy-summary.jsonl
```

Both reports exit 1 for the recorded regular losses. Raw capture needs
fresh paths outside the checkout. The [builds](build.py) use Blood
0.0.19 at 5e13f0cd with the example and library from 252c6a3.
Reviewer `native` reproduced the ordinary stock digest independently
from unmodified sources in the two-member workspace. The full workspace
produced a different digest. All four independent rebuilds matched the capture hashes. Both logged
hashes match the mixed run.
Each launch records its executable hash.

[Results](results.jsonl) retain per-launch counters and loss clocks
relative to launch start. Each loss lists previous attempt, verification,
next attempt, waiter start, send completion and EOF in nanoseconds.
When linked to a retirement it adds idle start, selection and retirement.
[Proof replay](proof.py) checks all eight whole-request loss intervals
with Lean 4.19.0. Compact replay trusts the raw validation of wire bytes,
worker identities, individual successful attempts and percentiles.
Reviewer `replay151` matched all 68 original projections against the raw
run but found a one-nanosecond pause could reverse a feasibility result.
The revised replay checks requested pauses, the rounded maximum, waiter
start and retirement accounting. The additional after_last counter
distinguishes retirements with no further send attempt.
Keep [#4](https://github.com/davidfowl/wirelab/issues/4) open.

Reviewer `review139` replayed the saved observations at abbdc7d. A
changed follow-up 40 still passed with its previous attempt one
nanosecond after launch. This changed whether retirement could precede
the attempt. Replay now requires room for 38 earlier 30 ms sleeps in
that case, and accounts for the first hold in control launches. This
lower bound cannot reconstruct the omitted client timestamps.
