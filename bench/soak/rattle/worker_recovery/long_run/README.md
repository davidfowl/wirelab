# Did memory level off after repeated uploads?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) · [Measurements](samples.csv) · [Lean](Recovery.lean) · [Replay](replay.py)

**Six of eight native Rattle processes ended on a higher reading than
the previous period.** Across the eight starts, quiet resident memory
rose in 42 of the 48 periods in the second half. Two starts held their
final value for one or two more readings. None of the eight met all
the memory targets. We have no evidence of a repeatable plateau by
period 12. These samples cannot establish a leak.

![Quiet RSS for two runs of each upload workload. Six of the eight curves rise in the final period.](quiet.svg)

**What did the longer run reveal?** Start 1 stayed at 64,804 KiB in
periods 10 and 11. It then grew 3,328 KiB in period 12 and crossed the
absolute ceiling. Start 3 passed the longer growth check at +7.9%
despite exceeding the absolute ceiling by 7,088 KiB. Its first half
had already reached 68,748 KiB. Keep the cold check even on longer
runs. All eight missed it, five missed full growth and three exceeded
the peak allowance. The live command exited 1.

**Where did the increase show up?** In all 96 quiet snapshots, the
anonymous part of resident memory accounted for everything except
756 KiB. The kernel reported zero swap throughout those snapshots.
Total rollup RSS matched each preceding quiet reading in this run.
They are sequential measurements and can differ. Private dirty pages
overlap anonymous pages. These counters cannot separate live allocations,
stacks and reusable pages held by the allocator.

**Next experiment.** Test cleanup after large buffered transfers in a
separate native build. Compare with this listener under the same work
and check small requests and reconnects. [Unconditional cleanup](../)
raised CPU on reconnects and missed mixed peaks, so the intervention
needs a control that never triggers it.

| Start | Work | First KiB | Last KiB | Cold growth | Full growth | Last rise | Peak KiB | Limit KiB |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | fixed keep | 30,548 | 63,280 | +35.8% | +14.4% | 10 | 63,280 | 67,096 |
| 1 | fixed rotate | 33,192 | 68,132 | +61.9% | +18.8% | 12 | 68,132 | 67,092 |
| 2 | chunks keep | 23,808 | 70,164 | +131.9% | +14.9% | 12 | 70,164 | 67,092 |
| 3 | chunks rotate | 34,608 | 74,184 | +57.3% | +7.9% | 12 | 74,184 | 67,096 |
| 4 | chunks rotate | 37,704 | 67,008 | +53.5% | +9.7% | 12 | 67,008 | 67,096 |
| 5 | chunks keep | 28,920 | 65,756 | +55.4% | +27.6% | 12 | 65,756 | 67,092 |
| 6 | fixed rotate | 31,060 | 66,100 | +61.6% | +12.7% | 11 | 66,100 | 67,096 |
| 7 | fixed keep | 29,316 | 59,424 | +48.5% | +9.9% | 12 | 59,424 | 67,092 |

## Did every client progress?

All 10,368 counted responses succeeded, with no upload refusals or
recorded traffic errors. The slowest timed small GET took 103.86 ms
against a two-second limit. All 96 periods ended with 32 MiB of credit
free, two sockets and 67 threads. The longest gap between in-flight
memory observations was 403 ms. Shorter peaks can escape sampling.

Every period includes 24 uploads, 60 independently timed GETs and
24 successor GETs. Credit and adapter probes are separate. The small
GET p99 below takes the worst period p99. With 60 timings it is the
maximum. Server CPU per counted response includes startup, quiet
intervals and shutdown. The other clocks cover the active intervals
alone. Server CPU sums all threads. The driver columns come from
the client thread's scheduler counters. Its queue delay is time
runnable but waiting for a CPU. It cannot explain any individual
slow request.

| Start | Server µs per success | Small GET p99 ms | Active server CPU ms | Driver CPU ms | Driver queued ms | Active wall ms |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 11318.5 | 103.86 | 13869 | 4539 | 775 | 7265 |
| 1 | 5729.1 | 27.31 | 7160 | 1815 | 296 | 3258 |
| 2 | 6219.3 | 17.8 | 7806 | 2631 | 267 | 3870 |
| 3 | 7047.3 | 41.25 | 8891 | 2313 | 466 | 4011 |
| 4 | 3936.5 | 28.82 | 4861 | 1503 | 237 | 2439 |
| 5 | 5817.5 | 13.24 | 7319 | 2370 | 273 | 3526 |
| 6 | 5849.7 | 26.07 | 7319 | 2235 | 196 | 3466 |
| 7 | 4298.5 | 18.69 | 5322 | 1419 | 216 | 2303 |

## How the checks work

Each process starts cold. The [driver](measure.py) runs the [same
work as the shorter experiment](../turnover/measure.py). Each of 12
periods opens fresh connections for three consecutive waves.

* Eight clients reserve 4 MiB each before sending payloads. The budget
  must show zero available. Twenty clients complete independent GETs.
  Each upload has a checked length and checksum and an immediate
  successor GET on its original connection.
* The keep case reuses all 29 connections across three waves. Rotate
  replaces only the eight upload sockets between waves, after EOF.
  The twenty other clients and the control socket stay connected.
* After each period the clients close. The original [quiet checks](../../../run.py)
  wait for credit and socket recovery, record counts, query the
  application and sample resident memory. The new snapshot then reads
  Linux `smaps_rollup` outside the active interval. Each process must
  stop cleanly. The second pass reverses the order of workloads.

The [attempts](attempts.csv) retain all three decisions. Both growth
checks use the original quiet RSS in KiB with no discarded warmup.

| Check | Before | After | Miss |
| --- | --- | --- | --- |
| Cold growth | Period 1 | Higher of 2 and 3 | After exceeds 110% of before |
| Full growth | Highest of 1–6 | Highest of 7–12 | After exceeds 110% of before |
| Absolute peak | Startup RSS | Highest reading including in-flight and quiet samples | Increase exceeds 64 MiB |

A rise is any increase from the preceding period, including a rebound
below a prior maximum. Periods are one-based in the report. Raw CSV
periods start at zero. The last rise and number of rises into periods
7–12 describe the observations. They do not change the pass criteria.

## What is proved?

[Recovery.lean](Recovery.lean) recomputes both growth decisions on the
saved readings with integer arithmetic. An exact 10% increase passes.
A [negative control](test_replay.py) flips one recorded decision and
requires the comparison to reject it. The model also checks three
limits of the method.

* `coldMiss` uses the [earlier one-byte measurements](../fixed_length/longer/samples.csv).
  The full window passes despite an early miss.
* `lateRise` uses a synthetic series that reaches exactly the allowed
  increase in period 12 and crosses it in period 13.
* `finiteEvidence` proves that when the ceiling admits two levels over
  10% apart, any finite history within it is compatible with two
  continuations. One stays constant and one makes arbitrarily late
  upward jumps. Both stay below or at the ceiling.

These results concern the decision rule. They assume the readings.
They cannot prove future behavior of the native program or the OS.
Rattle checked the build. This run uses the ordinary request handler
without a diagnostic barrier, explicit allocator cleanup or pool patch.

## Repeat on Linux

From the repository root with the [pinned tools](../../../../../docs/guide.md#toolchains),
check the saved data. The replay checks identities, periods, every
[wave](waves.csv), credit, client progress and measured limits.
A successful replay confirms that the saved results agree with the
checks, including failures.

```sh
dir=bench/soak/rattle/worker_recovery/long_run
pkg=bench.soak.rattle.worker_recovery.long_run
python -B -m "$pkg.replay" "$dir" --lean
python -B -m unittest "$pkg.test_replay"
python -B -m "$pkg.chart" "$dir" | cmp - "$dir/quiet.svg"
```

For fresh measurements choose a new output path. The live command
exits 1 when a target is missed. Preserve that exit status and the
records for replay.

```sh
git worktree add --detach ../series-server e731dde4
(cd ../series-server/src/rattle && bazel build --lockfile_mode=error :soak)
binary=../series-server/src/rattle/bazel-bin/soak
out=../series-run
python -B -m bench.soak.rattle.worker_recovery.fixed_length.routes "$binary"
status=0
python -B -m "$pkg.measure" "$binary" "$out" || status=$?
python -B -m "$pkg.replay" "$out" --lean
python -B -m "$pkg.chart" "$out" > "$out/quiet.svg"
test "$status" = 0
```

We measured [e731dde4](https://github.com/davidfowl/wirelab/commit/e731dde4)
on shared Linux with a four-CPU quota. The native build used the audited
Bazel action graph on memory-backed storage with the pinned compiler
and cached standard library. The executable matched its verdict. Its
hash differs from the [previous series](../allocation/bounded/), which
used an earlier revision. The host denied network namespace creation.
Timed processes ran one at a time on temporary loopback ports. Each
period includes quiet time. Sustained load on separate hosts and an
independent clean rebuild remain open.
