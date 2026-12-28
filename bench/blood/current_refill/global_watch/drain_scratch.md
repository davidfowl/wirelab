# Can closing guests share one discard buffer?

RFC 9112 §9.6 and the [local drain policy](../../../../spec/CONNECTIONS.md)
allow a closing guest to hold its seat until peer shutdown or a drain
deadline. In [turnover traces](turnover.md) the time from output
shutdown to vacancy exceeded the interval from vacancy to the accept
call. This includes client work. The local watch and returning workers
already serialize a nonblocking sweep under their table lock.

Try keeping a lazy discard buffer in that table on the disposable
[prefix mirror](prefix_mirror.md) build. Start and finish each receive
with logical length zero outside the call. Do not store received bytes
on the guest or hand the buffer to a worker. Retain at most one 8 KiB
block per watch, including while idle. Keep the 16-read quota, return
to the table on WouldBlock, request another turn on quota exhaustion,
and release the seat only through the original paths. Preserve deadlines,
the two polls and the original publication and wake rules.

Check the actual receive path, capacity growth and retained bytes before
judging the trade. Run the existing public admission and split checks,
including the strict one-second bound. Late final sends still count
as misses. A faster sweep cannot make a previous request arrive sooner
on a fixed schedule.

## What the change saved

The [adapter](drain_scratch.py) reduced observed buffer growth from
**16 times to one** across eight successive connections on a table.
The original gave each sweep a fresh buffer, including the EOF sweep.
The candidate retained 8,192 bytes of capacity in the table. It cleared
the logical length after each receive and dropped capacity above the
block size. No new lock or wake. The ordinary receive path stays intact.

The [native test](test_drain_scratch.py) runs the generated sweep,
seat operations and real nonblocking sockets. One byte then WouldBlock
parks the guest. A write shutdown then EOF frees its seat. The second
fixture limits the test receive to one byte and fills the 16-read
quota. All 16 reads must finish, the guest must stay seated and the
caller must get a request for another turn. Omitting the clear,
taking a seventeenth read, losing the continuation and returning to
fresh storage all failed. The fixture substitutes directory and
departure callbacks. Capacity changes do not measure allocator calls,
process memory or lock duration.

[Lean](DrainScratch.lean) bounds bytes read per turn at 131,072 given
the block and read limits, and retained capacity at 32 KiB over four
tables. Six native guard decisions match Lean, including both sides
of the block boundary. This bound excludes allocation overhead and
temporary growth during a receive.

The first [TLC model](DrainScratch.tla) allowed capacity growth
only on positive reads. The native growth count showed this missed
the initial reserve on an EOF sweep. Allowing growth even on zero
or failed reads expanded the check from 6,531 to 7,311 distinct states.
The native test also forces capacity above 8 KiB after every receive,
including WouldBlock and EOF. Removing the drop failed that test.

TLC models one returning worker and one watch on distinct guests
sharing the same table. A waiting caller can observe contention.
Each can enter once. It uses representative lengths and capacities,
with one step each to read, clear and decide. The [six controls](test_drain_scratch_model.py)
detect entering without exclusion, stale length, excess retention,
early release, lost continuation and a seventeenth read.
[Vigil](../../../../spec/vigil/refill_news.vigil) checked the last
clear and continuation in 30 states with two deliberate faults.
These models assume serialization by the existing table mutex.
They do not establish scheduler progress or elapsed time. No Vigil
judge connection is claimed.

## Admission

The [12 full](drain-full.jsonl) and [eight uneven](drain-skew.jsonl)
cases each verified 512 reuses. All 84 ordered pairs, three EOFs,
384 interleaved replies, [six public and handover checks](drain-gates.txt)
and [three first idle returns](drain-first-idle.jsonl) passed.
The longest connect through verified reply among 65 arrivals was
317.621, 269.364 and 260.045 ms at one, two and four watches.
These are single orders of a bounded admission test.

[Forward split checks](drain-split.jsonl.gz) missed **five of 12**
waits. Three were untraced. In the other two the earliest attempts
at the final suffix were 1000.101 and 1103.479 ms. Even an immediate
handover then could not meet the deadline on those schedules.
Reply verification and transmission of the next request include
client scheduling. Neither clock records the first legal vacancy.

Each row covers four launches. CPU times are process medians in ms,
memory is median peak server RSS in KiB. All traces include 328
checked incumbent replies per launch. Keep the original gate and
all [earlier misses](prefix_mirror.md).

| Order | Watches | Passes | Worst wait ms | Server CPU ms | Client CPU ms | Peak KiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 1 | 2 | 1028.235 | 47.653 | 57.931 | 2684 |
| Forward | 2 | 2 | 1108.640 | 64.339 | 60.038 | 2832 |
| Forward | 4 | 3 | 1001.836 | 91.077 | 77.368 | 3116 |
| Reverse | 1 | 2 | 1074.767 | 78.647 | 85.188 | 2702 |
| Reverse | 2 | 2 | 1018.788 | 73.357 | 76.010 | 2848 |
| Reverse | 4 | 2 | 1055.877 | 98.104 | 82.670 | 3132 |

In the [independent reverse](drain-split-reverse.jsonl.gz),
admission_model rebuilt the example at 74a3a599 and matched the
digest. All four original fixture tests passed. The fifth test
forcing excess capacity came later. Three traced and three plain
waits missed. In the traced misses the earliest final attempts came
at 1051.405, 1015.733 and 1004.128 ms. Both orders exit 1.

In total **11 of 24 waits missed**, the same count as the previous
prefix experiment on other schedules. All five traced misses had
late final attempts on every incumbent. Six plain misses lack that
detail. A capacity win here is insufficient reason to take on the
extra retention. Keep this off the shipping path and look earlier
in the split exchanges. There is no active throughput comparison.

## Repeat

Use the [native setup](natural_vacancy.md#repeat) and fresh
destinations. Use the exclusive timing lock on loopback and preserve
both orders. For the independent capture add `--reverse` to the
split command. Run replays separately to keep their exit codes.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
pin=df5908dd5932b18d1bc7a6a29fa2af00e66b8fe31724f835a99d25ffae92f93f
python -B -m "$m.drain_scratch" "$out/store"
python -B -m "$m.drain_scratch" "$out/example" --example
python -B -m unittest "$m.test_drain_scratch" "$m.test_drain_scratch_model" "$m.test_prefix_mirror"
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.first_idle" "$out/idle.jsonl" --capture "$out/example" --drain-scratch
taskset -c 0,1 python -B -m "$m.vacancy_gate" --drain-scratch --binary "$out/example"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --drain-scratch --binary "$out/example" --split "$out/split.jsonl.gz"
python -B -m "$m.vacancy_gate" --drain-scratch --split "$d/drain-split.jsonl.gz"
python -B -m "$m.vacancy_gate" --drain-scratch --split "$d/drain-split-reverse.jsonl.gz" --reverse
```
