# How much does a watch spend opening queue probes?

[Ordinary reuse](armed_reuse.md) cost more server CPU with four watches
than with one. Under continuous queue pressure each watch may make
two fresh observations every 2 ms. Test one change to the armed
release build. Give each watch the existing [level-triggered probe](pressure.blood.in).
Retain the registration until handback or teardown. Clear the report
vector and check current readiness on every observation. Setup failure
falls back to a one-shot check. Leave workers alone.

Keep the [two observations](README.md#reuse-a-registration-never-a-queue-observation),
election and release clocks, idle wake, last socket check and original
deadlines. RFC 9112 §§9.3.2 and 9.6 and local #303 policy still require
ordered replies, protected partial heads and announced handover.
The split deadline is strictly less than one second including client
scheduling. No retries. A cheaper miss is still a miss.

Pair the original fixed-count and crowded reuse checks at one, two
and four watches. Reverse both watch and build order independently.
Keep eight slots and eight workers. Expect fewer registrations in
separate syscall counts, and lower server CPU per 2,048 verified replies
if setup materially contributes to the cost. Preserve client CPU,
RSS, first and reused exchange p99 and every failure. Exercise the
same public, handover, split, full and uneven checks. No speed ranking.

## Decision

Keep registration reuse for further evaluation with multiple watches.
It cut server CPU in both orders at two and four watches. At four,
the saving was 23% and 33%. Peak server RSS rose by 108 and 80 KiB
and the first response p99 got worse in both. Single-watch CPU went
in opposite directions. This change does not solve the split deadline.
Keep the shipping listener unchanged.

[First](armed-pressure-pairs.jsonl) and
[independent reverse](armed-pressure-pairs-reverse.jsonl) verified
16,316 responses on armed and 16,269 on registered across both
workloads. All 24 checks passed with no lost requests, unannounced
EOFs or cut batches. The different totals come from the three-second
crowded checks on shared CPU 0. Reviewer rattle_watches independently
rebuilt the examples from fresh Blood source exports and reversed the
paired checks and split order. This was the same host.

The table compares only the fixed 2,048 replies per process with 16
clients on CPU 0 and the server on CPU 1. Each pair is armed / registered.
CPU and client-observed p99 times are ms. Peak is server RSS in KiB.
First includes connect. Reuse starts at the send attempt. Clients pause
between requests. These are two observations per width on one server
CPU, with no evidence of how throughput scales as cores are added.

| Order | Watches | Server CPU | Client CPU | Peak | First p99 | Reused p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 1 | 388.1 / 446.0 | 504.5 / 612.0 | 2700 / 2764 | 262.06 / 304.69 | 4.43 / 5.79 |
| First | 2 | 500.0 / 476.3 | 570.6 / 602.6 | 2832 / 2904 | 255.42 / 225.48 | 1.69 / 2.09 |
| First | 4 | 684.3 / 530.0 | 605.1 / 584.5 | 3072 / 3180 | 247.08 / 259.28 | 5.05 / 2.61 |
| Reverse | 4 | 805.4 / 537.9 | 783.5 / 768.3 | 3096 / 3176 | 263.23 / 268.73 | 10.71 / 3.59 |
| Reverse | 2 | 617.0 / 526.9 | 672.4 / 674.0 | 2828 / 2904 | 246.06 / 221.25 | 3.08 / 2.02 |
| Reverse | 1 | 518.7 / 376.1 | 722.2 / 550.6 | 2688 / 2764 | 244.23 / 223.05 | 4.99 / 2.08 |

Under the crowded workload on **one shared CPU**, the registered
build used less server CPU in all three forward comparisons and more
in all three reverse comparisons, including per verified response.
At four watches its response count was 680 versus 649 in the first
order and 638 versus 646 in reverse. The two runs support no claim of
a consistent saving under shared scheduling.

## Where setup matters

The [generator](armed_pressure.py) applies registration reuse to the
[armed release](armed_move.md) room. Each watch can keep an additional
descriptor and report vector. It checks the current queue before taking
the table and again after reading the shared epoch. A failed wait
gives no positive observation. Workers retain their one-shot probes.

In a [separate syscall count](armed-pressure-calls.jsonl) each store
had 512 seats and one new arrival. All six retired only the oldest
peer and verified 512 more requests. Each pair shows armed / registered.
These process-wide totals include worker calls. Tracing changes timing.
They establish a reduction in setup under this fixture only.

| Watches | epoll_create1 | epoll_ctl | All epoll waits |
| ---: | ---: | ---: | ---: |
| 1 | 155 / 96 | 672 / 613 | 2,023 / 2,039 |
| 2 | 265 / 163 | 873 / 769 | 2,777 / 2,806 |
| 4 | 499 / 271 | 1,199 / 957 | 4,525 / 4,324 |

## What the split case needs instead

The [ordinary and paired handover checks](armed-pressure-gates.txt)
passed 6/6, with zero descriptor growth in all three loops. All
[12 full](armed-pressure-full.jsonl) and [eight uneven](armed-pressure-skew.jsonl)
cases passed at 512 total slots with 512 subsequent replies per case.
The slowest of 65 waiters took 327.732 ms.

The original strict split deadline passed just
[2/12](armed-pressure-split.jsonl.gz) and
[5/12 in independent reverse](armed-pressure-split-reverse.jsonl.gz).
The previous armed build passed 12/24 in separate trials. No inference
about a change in pass probability follows from this difference.

Eight misses lack intermediate timestamps. In **all nine traced
misses** even the first of eight final attempts came after one second.
Before that send, the owner still has an incomplete next request.
There is no idle owner to replace. The registration is only useful
when there is an idle candidate to check. Eliminating every operation
after the first final attempt would have recovered zero of these nine.

For example, in the first four-watch miss with tracing, the earliest
finisher had a 201.386 ms lead. The 39 required sleeps cost 1,170 ms.
Extra sleep cost 17.257 ms and send completion to reply verification
cost 13.111 ms across those exchanges. Writes and other client work
consumed the remaining margin. The last attempt started at 1,003.772 ms
and the waiting client finished 1.089 ms later. Verification includes
driver scheduling and reads. It does not measure server execution alone.

In the slowest reverse trial, even the smallest sum of actual sleeps
less its owner's lead was 1,010.849 ms. In the other eight traced
misses this lower bound was below one second. The [cutoff](cutoff.md)
cross-check keeps all 328 replies per trace and finds the first point
at which mandatory pauses alone put every path beyond the deadline.
Earlier visits and client scheduling both matter.

## What the controls establish

Review caught a third way a watch can end. The first build only
released the extra registration explicitly at retirement and normal
close. No traffic results use that build. The tested one also releases
it on direct discard, including an abandoned watch. Release empties
the option before attempting close, so later discard sees no poller.
The listener socket can already be closed on exceptional teardown.

The [composition test](test_armed_pressure_model.py) extracts the
generated Blood and checks the exact room delta and the order of both
probes. The native discard fixture uses a real poller and wake handle.
It checks the result of close and that the option emptied. Removing
the release fails. The [native queue fixture](test_pressure_native.py)
catches an edge-only registration while the client is still queued
and a stale positive after accept.

[Pressure.lean](Pressure.lean) bounds registrations under successful
setup and requires publication of intervening drains for its positive
queue implication. [TLC](Pressure.tla) covers one queued peer at a
time and up to two rival drains with atomic publication. It challenges
stale readiness, edge-only polling and ignored epoch changes. Assume
no wraparound or invisible withdrawals. Neither proves OS behavior.

[Vigil](../../../../spec/vigil/refill_news.vigil) checks the existing
two observations and the new EndWatch scenarios with zero or one
extra poller. They cover successful close on discard, an empty option
and prior handback. Omitting release violates the end balance. Closing
again violates both ownership and end balance. The first run expected
only the ownership failure. The corrected expectation requires both.
These are finite model checks. The native fixture tests the same
postcondition separately. No claim of a judged shutdown trace, close
error recovery or progress under arbitrary scheduling.

## Repeat

Use the [release setup](release_move.md#repeat), timing lock and a
fresh directory. Reverse the paired checks and split check on a second
build with new paths and `--reverse`. Both split replays here exit 1.
Replay pairs and syscall counts by omitting `--capture` and both paths.

```bash
m=bench.blood.current_refill.global_watch
pin=2228e1c74d9d64f99c385b5846e10f74948a8f748ede7ec50fea58c4fa653da2
python -B -m "$m.armed_move" "$out/base"
python -B -m "$m.armed_move" "$out/old-store" --store
python -B -m "$m.armed_pressure" "$out/example"
python -B -m "$m.armed_pressure" "$out/store" --store
taskset -c 0,1 python -B -m "$m.pressure_pair" "$out/pairs.jsonl" --capture "$out/base" "$out/example"
taskset -c 0,1 python -B -m "$m.pressure_pair" "$out/calls.jsonl" --calls --capture "$out/old-store" "$out/store"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --armed-pressure --binary "$out/example"
for mode in full skew; do
  taskset -c 0,1 python -B -m "$m.$mode" "$out/$mode.jsonl" --capture "$out/store" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.vacancy_gate" --armed-pressure --binary "$out/example" --split "$out/split.jsonl.gz"
bash scripts/ci/vigil.sh
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
python -B -m unittest "$m.test_pressure" "$m.test_pressure_native" "$m.test_armed_pressure_model" "$m.test_armed_reuse" "$m.test_armed_move_model" "$m.test_armed_move_native" "$m.test_pressure_pair"
```
