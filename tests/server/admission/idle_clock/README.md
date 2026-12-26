# How old is the next idle read?

A listener polls at 100 ms. The worker finished a reply at 30 ms and began
waiting again. A queued client needs its slot. At 1,500 ticks per second the
two samples are 45 and 150 ticks. [The previous conversion](https://github.com/davidfowl/wirelab/blob/1cb40e6/src/csharp/IdleSlots.cs)
divided each by `1500 / 1000 = 1` and retired the reader after only **70 ms**.

## Local rule

[IdleSlots](../../../../src/csharp/IdleSlots.cs) compares whole milliseconds
at each sample, using a common epoch. Given elapsed ticks `t` and a fixed
positive frequency `f`, the stamp `m` must satisfy

```text
m × f ≤ t × 1000 < (m + 1) × f
```

The [100 ms policy](../../../../spec/CONNECTIONS.md) compares two stamps.
A difference of 100 implies more than 99 ms between the **represented**
times. At 1 GHz, ticks 999,999 and 100,000,000 qualify. A coarse clock
cannot establish wall time within a tick. Eligibility alone does not imply
a close. The listener still checks capacity, queue pressure and the reader.

## Reproduce #172

From the repository root with the pinned SDK, Lean and Git history through
1cb40e6, run

```sh
source env.sh
d=tests/server/admission/idle_clock
lean "$d/Scale.lean"
dotnet run --project "$d" -c Release
python -m tests.server.admission.idle_clock.schedule
dotnet run --project tests/server/admission/cost -c Release
python tests/server/simulation/listener.py --controls
python -m tests.server.admission.busy_gap.control --keep "$(mktemp -d)/capture"
```

[The listener replay](schedule.py) substitutes a scripted socket and a
manual timer. Two builds run the [same 15 schedules](Schedule.cs.in). Only
the first restores IdleSlots.cs from 1cb40e6 and expects the original failures.

| Input with a single slot | Previous behavior | Corrected behavior |
| --- | --- | --- |
| 100 Hz | Division by zero before reading | Read and serve, retire at the eligible poll |
| 1,001 Hz, mark at zero | Retired at the first poll | Stamp 99 at first poll, 199 at second |
| 1,500 Hz, reply at 2 or 30 ms | Retired after 98 or 70 ms | Retain at 100 ms, retire at 200 ms |
| 1,000 Hz, origin −500 | Waiter still queued at 200 ms | Waiter served at 100 ms |
| No queued peer at the first eligible poll | Retain | Retain |

A third build clamps a negative scan cutoff to zero. All 14 original
schedules accepted it. The 1,001 Hz schedule rejects it at the first poll
because it incorrectly admits a reader stamped zero for retirement.

Other controls include 10 MHz and 1 GHz, a large positive origin and
eligibility at exactly 100 ms. Every corrected run checks the original
response, the waiting peer's response, disposal and graceful drain.

## What connects the proof to the code?

[Scale.lean](Scale.lean) proves the inequalities, the exact shortcut when
the rate is divisible by 1,000, and the strict lower bound. It also proves
that subtracting the epoch modulo 2⁶⁴ recovers any smaller elapsed tick
count and that multiplication by 1,000 fits in 128 bits. Custom providers
start at listener construction so negative origins cannot be mistaken for
busy or retiring slots. The system provider retains its absolute stamps
for [Linux trace comparisons](../busy_gap).

[Program.cs](Program.cs) compiles the production file directly. It checks
the inequalities using BigInteger on 157,632 samples across 13 rates and
six origins. It checks 84 out-of-range samples for overflow and constructs
two slots at different times to detect separate epochs. The warmed cost
check measured zero allocated bytes over 10,000 wait/resume pairs. There
is one shared clock object per listener. The test excludes startup costs.

The proof assumes a monotone clock, a fixed positive rate, less than a full
64-bit turn and a stamp representable as a nonnegative signed 64-bit value.
It does not verify the compiler, runtime arithmetic, timer delivery or
scheduling. The executable checks sample that gap. The Linux control uses
real sockets and must reject a private build polling after 10 ms.

## Integration replay

Reviewer `review139` reproduced the nine Lean results, sample matrix,
both listener suites, the 1,001 Hz control and both private trace builds
at aaca401. One loaded run at that revision failed setup in
`shutdown.olderFixed.expire` because setup consumed the deadline separation.
An isolated repeat passed all 3,908 .NET server schedules, as did the
combined builds at a468145 and 73657ee.

At 73657ee the unchanged busy test saw EOF for client 87 on follow-up 5
after a 72.34 ms pause, 327.14 ms between attempts. The isolated repeat
lost client 5 on follow-up 34 after a 230.53 ms pause, 238.15 ms between
attempts. Both remain failures under [#4](https://github.com/davidfowl/wirelab/issues/4).
Neither recorded worker events. The Linux system clock uses the same
absolute nanoseconds divided by one million in both implementations.

A separate `python -m tests.library.busy_progress` capture at 39b4915
and its replay completed 5,248 replies in each of four workloads. In
the observed whole-request workload, the longest client pause was
114.136 ms. The waiter took 1,282.025 ms, with 1,277.369 ms before accept
and 4.656 ms from accept to verified reply. The 10 ms control was rejected
after 21 whole ticks. These measurements cannot explain the earlier EOFs.
