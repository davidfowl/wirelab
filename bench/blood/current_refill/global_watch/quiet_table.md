# Can the watch sleep while no local seat could be retired?

[Handoff timings](turnover.md) put the successful accept call
microseconds after a vacancy in the instrumented cases. Try cutting
work before that point. On a full watch, while every seated guest
is closing, has an upload, has a partial head or lacks an idle
timestamp, skip the periodic admission check. Guests held by workers
cannot be retired from the table either. Only the local watch can
retire a local seat. Count possible candidates before age checks.
Reconsider pressure on the first return to idle, preserving the
existing timer, readiness, vacancy and shutdown wakes.

Preserve both queue samples and the final read, and the grouped
owner and generation checks. Keep the oldest eligible idle guest
rule and protect incomplete work. RFC 9112 §§9.3.2 and 9.6 still
apply. No extra sockets, slots, workers or change to the one-second
gate. Check both split orders, ordinary admission and handover,
full and uneven demand, and exact replies under interleaving.
Measure saved polling separately from latency.

A candidate count also touches the ordinary path even when no
admission is due. Repeat the [existing demand comparison](demand.py)
against pinned Hyper over 1,000 warm connections and 100 active,
with four and eight request workers, two and four watches, plus
the original single-watch control. Require the same worker and
watch count to beat Hyper in both shapes and both orders at the
unchanged thresholds. Check all active at 100 and 1,000 connections
against the same Hyper, shipping Blood and nginx x4 separately.

## What changed

[The patch generator](quiet_table.py) counts finite published stamps
in the guarded table on e19c5f8a. A seat can count before it is old
enough to retire. Add on `sit`, subtract before `stand`, and sample
the count with the clock under the same lock. A grouped zero skips
both `make_room` and its pressure timer. The watch announces its wait
before inspection. A worker that turns zero into a positive count
on a full table adds a reason to ring the existing bell if the watch
is waiting. Ordinary earlier deadlines and vacancy wakes still apply.
No global clock, new polling object or count shared between rooms.

[Lean](QuietTable.lean) proves the one-seat count update and its
bound for tables shorter than 2⁶⁴, and the skip and wake decisions.
It relies on the one-owner invariant in room.blood. Insertion is into
an empty seat, and a parked guest's stamp cannot change before removal.
[Tests](test_quiet_table.py) compile the emitted Blood stamp and
seat operations with publication and socket effects stubbed. They
compare 36 decisions with Lean and detect counting a prefix, retaining
a withdrawn seat, missing the first return and probing unconditionally.

[TLC](QuietTable.tla) explored 1,296 states for two seats and two
workers including repeated polls and delayed flag checks. It found a
timerless poll with two candidates and one sticky wake. All five
[mutants](test_quiet_model.py) failed. It assumes serialized table
access, coherent waiting flags and a sticky bell. A pending ring
counts as coverage. There is no fairness or deadline proof.
[Vigil](../../../../vigil/models/refill_news.vigil) checked one
snapshot against idle and partial returns and caught three mistakes.
These schedules are model checked. No build marks were judged.

## Which checks distinguish the change?

[Full](quiet-full.jsonl) passed 12/12 and [uneven](quiet-skew.jsonl)
8/8. With 65 arrivals the last waited 317, 274 and 265 ms at one,
two and four watches. [Public and handover checks](quiet-gates.txt)
passed 6/6. Ordered heads covered 84 pairs and interleaving checked
384 replies. With eight split heads, [finishing just one](first_idle.py)
then adding a waiter admitted it in [111–123 ms](quiet-first-idle.jsonl)
and all seven others finished. But the [same run without the added
wake](quiet-no-ring.jsonl) also passed in 120–141 ms. This socket
schedule cannot tell whether the watch slept through the return.
A separate native test places the worker just after the zero-count
snapshot. It extracts the non-closing parking path from `put_back`
with no earlier deadline, shutdown, vacancy or fresh readiness report.
The exact decision requests a ring and the no-ring variant fails the
assertion. This isolates the call decision, leaving delivery untested.

In a separate checkout at 05235a7c, scale_driver reproduced the
after-snapshot result and found that appending `&& false` at the
post-lock call still passed. The added `test_ring_guard` compiles
that final condition for all four combinations of decision and
wait flag. It detects suppression and ringing without a waiting
watch. It substitutes a Boolean and a counter for the atomic
load and the ring.

[The native bell test](test_bell.py) goes one step further. It uses
the actual atomic flag, emitted guard, arm, ring and release functions,
a host poller and an initially empty event vector. After a zero-count
decision, publish the first local candidate and ring before a
zero-time poll. The event contains the wake token. Forcing the guard
false or removing the handle wake loses the token. The synthetic
room contains only the bell and flag. This checks delivery in one
order on this host. It does not force a concurrent worker to run,
check every interaction with socket events or bound the wake delay.

The [original](quiet-split.jsonl.gz) and [independent reverse](quiet-split-reverse.jsonl.gz)
split orders still missed 8/12 and 6/12 one-second deadlines.
Seven of nine traced misses already had a late first final send
attempt. The other two began that attempt at 999.223 and 999.008 ms,
with 0.805 and 10.467 ms left in the observed path to a checked reply.
Five misses have no client marks. Preserve all of them.

| Watches | Passes of four | Server CPU ms | Client CPU ms | Peak RSS KiB |
|---:|---:|---:|---:|---:|
| 1 | 1 / 2 | 28 / 50 | 78 / 99 | 2680 / 2700 |
| 2 | 1 / 2 | 51 / 71 | 108 / 130 | 2836 / 2830 |
| 4 | 2 / 2 | 37 / 85 | 59 / 127 | 3098 / 3126 |

Each cell shows forward / reverse, using medians for resource use.
Separate [strace totals](quiet-calls.jsonl.gz) include startup and
teardown. With four watches, poll creation calls fell from 3,426
to 36, control calls from 3,452 to 62 and waits from 6,490 to 1,463.
All six instrumented runs missed. Fewer calls establish less poll
setup, with no evidence here of a reliable latency improvement.

## Does it scale?

Four shared CPUs, eight Blood workers and four watches below.
Blood uses 512 slots at 100 warm peers and 1,024 at 1,000, fixed
across watch counts at each point.
Each cell gives forward / reverse medians. PSS is measured while
sockets are open. Scheduling p99 ends at write start and exchange p99
runs from there through reply validation, including client time.
See [measurement limits and controls](SCALE.md).

| Active / warm | Server | GET/s | CPU µs/GET | Scheduling ms | Exchange ms | End PSS KiB |
|---|---|---:|---:|---:|---:|---:|
| 100 / 100 | Blood | 138246 / 101644 | 8.86 / 11.89 | 1.24 / 1.44 | 1.15 / 1.10 | 2799 / 2845 |
| 100 / 100 | Hyper | 109733 / 133957 | 10.83 / 7.93 | 1.56 / 0.81 | 2.38 / 1.09 | 2611 / 2566 |
| 1000 / 1000 | Blood | 107759 / 100298 | 11.66 / 12.05 | 10.81 / 8.19 | 18.47 / 8.78 | 4445 / 4715 |
| 1000 / 1000 | Hyper | 115712 / 120401 | 11.46 / 10.89 | 8.33 / 9.61 | 10.36 / 9.27 | 15339 / 15074 |
| 100 / 1000 concentrated | Blood | 69759 / 82890 | 11.09 / 9.98 | 1.44 / 1.86 | 1.87 / 1.79 | 3101 / 3159 |
| 100 / 1000 spread | Blood | 113666 / 101004 | 12.12 / 10.98 | 1.12 / 0.69 | 1.18 / 2.04 | 3199 / 3215 |
| 100 / 1000 | Hyper | 114433 / 117717 | 8.75 / 10.48 | 1.24 / 2.06 | 1.60 / 1.52 | 11982 / 11951 |

All 792,000 timed replies passed in [full activity](quiet-table-scale.jsonl)
and its [reverse](quiet-table-scale-reverse.jsonl). Four watches won
3/6 pairs against pinned Hyper at 100 and 2/6 at 1,000. The existing
checks against one watch and shipping Blood also missed. Keep the
nginx x4 rows as comparisons. In [uneven demand](quiet-table-demand.jsonl)
and its [reverse](quiet-table-demand-reverse.jsonl) all 200,000 timed
replies passed. Neither four nor eight workers with either two or
four watches beat Hyper in both shapes and orders. Three wins in five
spread pairs in reverse still lost on median rate. Retain the guard.
The next target is work repeated on every response, even when no
peer is waiting to enter.

## Reproduction

Use the [existing build environment and #373 modules](README.md#repeat-the-worker-and-demand-comparisons)
and [pinned comparison setup](SCALE.md). Keep loopback exclusive
and serialize timings with builds. Use fresh outputs. The store SHA
is below. Public, control and sweep pins begin bfb095e7, 9d84ea3d
and c2d5eabe. The independent builds from admission_model (public)
and scale_driver (stores) matched before the reverse captures.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
pin=c00c39cd4bd0df804fefa110099129ff3c18c7ec240a9160c5a041af80215583
python -B -m "$m.quiet_table" "$out/store"
python -B -m "$m.quiet_table" "$out/public" --public
python -B -m "$m.quiet_table" "$out/sweep" --sweep
python -B -m "$m.quiet_table" "$out/control" --without-ring
python -B -m "$m.build" "$out/guard" --example
python -B -m unittest "$m.test_quiet_table" "$m.test_quiet_model" "$m.test_bell"
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.public" --quiet --binary "$out/public"
taskset -c 0,1 python -B -m "$m.first_idle" "$out/idle.jsonl" --capture "$out/public"
taskset -c 0,1 python -B -m "$m.first_idle" "$out/broken.jsonl" --without-ring --capture "$out/control"
taskset -c 0,1 python -B -m "$m.quiet_calls" "$out/calls.jsonl.gz" --capture "$out/guard" "$out/public"
taskset -c 0,1 python -B -m "$m.public" --quiet --binary "$out/public" --split "$out/split.jsonl.gz"
taskset -c 0-3 python -B -m "$m.scale" "$out/scale.jsonl" --sha256 "$pin" --capture "$out" "$nginx" "$hyper" "$out/store"
taskset -c 0-3 python -B -m "$m.demand" "$out/demand.jsonl" --quiet-table --capture "$out/sweep" "$driver" "$hyper"
```

Use `--reverse` and new file names on the final three captures for
the second order. The last five replay commands below each return 1.
Keep the split order flags even during offline replay.

```bash
python -B -m "$m.first_idle" "$d/quiet-first-idle.jsonl"
python -B -m "$m.first_idle" "$d/quiet-no-ring.jsonl" --without-ring
python -B -m "$m.quiet_calls" "$d/quiet-calls.jsonl.gz"
python -B -m "$m.public" --quiet --split "$d/quiet-split.jsonl.gz"
python -B -m "$m.public" --quiet --reverse --split "$d/quiet-split-reverse.jsonl.gz"
python -B -m "$m.scale" "$d/quiet-table-scale.jsonl" --sha256 "$pin" --pair "$d/quiet-table-scale-reverse.jsonl"
python -B -m "$m.demand" "$d/quiet-table-demand.jsonl" --quiet-table --pair "$d/quiet-table-demand-reverse.jsonl"
```
