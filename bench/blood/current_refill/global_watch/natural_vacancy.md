# Can a natural departure spare the elected connection?

The [existing reservation](MODEL.md#a-natural-vacancy-during-a-reservation)
prevents another watch taking the last queued client before the owner
finishes its final poll. That watch can still publish a new vacancy
while the owner checks its idle connection. A queued client can then
use the free slot. Test a stronger local rule for #303 on the
disposable guarded adapter.

Keep the shared reservation, both observations of demand, oldest
eligible idle choice, confirmation interval and final input check.
If the socket has input, hand it to a worker as before. Otherwise
inspect the same four publication arrays together after the poll.
With any zero slot, restore the guest to the same seat and cancel
the retirement. With no vacancy, permit the existing retirement.
Linearize this decision at that inspection. A later departure can
still race a committed retirement. Do not infer that seeing a
vacancy guarantees acceptance. Retain the original one-second
admission and reuse gates, including RFC 9112 §§9.3.2 and 9.6 order
and close handling. Do not change workers, slots or body budget.

## What changed

[The adapter](natural_vacancy.py) keeps the pinned guarded build
from e19c5f8a. In grouped `give_up`, after the ordinary zero-time
socket poll reports no input, use `choose(dir, 0, 0).full`. The
detached owner is still counted as occupied. Only zero represents
a vacant seat. Reading the epoch alone misses the interval between
publishing zero and advancing history. If there is room elsewhere,
`sit` restores the original guest, deadline and stamp under the
owner's existing table lock. There is no new local vacancy, so
`finish_turn` ends the reservation and clears the batch budget.
The worker handover path, including its last read, is unchanged.
This is a Blood directory rule. Neither native Rattle nor C# uses it.

There is a cost. An extra scan holding publication locks now sits
between the last readiness poll and close. Bytes arriving during
this interval were not sampled. A second check immediately before
closing is worth testing before considering any integration. This
experiment supplies no live qualification or throughput estimate.

## Results

The [native fixture](test_natural_vacancy.py) uses a real loopback
peer with and without a pending byte. It calls the compiled election,
reservation, stand, final poll, restore, release and publication code.
After the poll it injects one of three states for the rival room.
Leave it occupied, publish zero alone, or publish zero and advance
history. These are controlled schedules with one seat per room.
All six combinations passed. The prior guarded build's extracted
path retired an extra guest. Checking only the epoch or checking
before the poll also fails. The test uses a synthetic election clock,
a reduced table, a stub for leave_place and no HTTP handler.
It checks the observed readable socket by polling it again.
There is no assertion about unseen traffic or a real second accept.

[Lean](NaturalVacancy.lean) proves the combined full check and
decision for a stable snapshot represented by four lists. Seventeen
native cases check every vacancy position or none in one, two and
four rooms with two seats apiece. Ignoring zero failed.
[TLC](NaturalVacancy.tla) covered 81 distinct states starting with
a single confirmed reservation, two seats, one departure and one
waiting client. [Seven mutations](test_natural_vacancy_model.py)
failed. TLC found either acceptor could win after a departure
between the decision and the physical close. [Vigil](../../../../vigil/models/refill_news.vigil)
checks the final decision, including an epoch lag, missing input
and an early sample. These are scenarios without judged marks.
The models omit fairness, time bounds and repeated reservations.

The [full store](vacancy-full.jsonl) passed 12/12 and [uneven
demand](vacancy-skew.jsonl) 8/8, with 512 reuses per case. All 84
ordered pairs, three EOF checks and 384 interleaved responses passed.
The longest whole exchange with 65 waiters was 329, 262 and 405 ms
for one, two and four watches respectively. All six [ordinary and
paired public gates](vacancy-gates.txt) passed.

**The [split gate](vacancy-split.jsonl.gz) still failed 7 of 12
cases.** In the three traced misses, the earliest attempted final
suffix came at 1020.252, 1012.439 and 1003.686 ms respectively.
The sum of actual sleeps less head start alone did not force a miss
in any trace. Earlier exchanges and client scheduling still matter.
Four untraced misses cannot be attributed. Each trace verified 328
incumbent replies. Each row below summarizes four launches. CPU
times in ms and server peak RSS in KiB are medians.

| Watches | Passes | Worst wait ms | Server CPU ms | Client CPU ms | Peak KiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 2 | 1040.456 | 59.38 | 73.98 | 2684 |
| 2 | 2 | 1015.966 | 69.70 | 81.48 | 2832 |
| 4 | 1 | 1015.408 | 95.76 | 83.20 | 3126 |

## Independent reverse order

A separate archive of ee8cb54f rebuilt the example with the same
digest. Both native and both model tests passed. The [reverse
capture](vacancy-split-reverse.jsonl.gz) also missed seven deadlines,
including three traced misses. The first attempted final suffix came
at 1023.135 and 1013.957 ms in the one-watch traced misses. With
four watches it came at 995.636 ms. Another 6.250 ms elapsed until
the waiter reply was checked. That interval includes transmission,
server work and client scheduling. It cannot identify a server cost
for the extra scan. Actual sleep floors alone forced no traced miss.

| Watches | Passes | Worst wait ms | Server CPU ms | Client CPU ms | Peak KiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 | 1024.119 | 45.19 | 71.62 | 2684 |
| 2 | 2 | 1008.333 | 66.32 | 71.39 | 2836 |
| 4 | 2 | 1028.110 | 79.98 | 77.89 | 3106 |

## Repeat

Use [the native environment](relay.md#repeat) with a fresh output
directory. Run each command separately to retain failures. For an
independent reverse order pass `--reverse` at capture and replay.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
pin=b554ee9988c0bb2f525ef652aa42ee87ea9f376ffb6b39f3dd88a6a1daaeb456
python -B -m "$m.natural_vacancy" "$out/store"
python -B -m "$m.natural_vacancy" "$out/example" --example
python -B -m unittest "$m.test_natural_vacancy" "$m.test_natural_vacancy_model" "$m.test_turn"
vigil/bin/vigil check vigil/models/refill_news.vigil
vigil/bin/vigil mutants vigil/models/refill_news.vigil
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.vacancy_gate" --binary "$out/example"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --binary "$out/example" --split "$out/split.jsonl.gz"
python -B -m "$m.vacancy_gate" --split "$d/vacancy-split.jsonl.gz"
python -B -m "$m.vacancy_gate" --split "$d/vacancy-split-reverse.jsonl.gz" --reverse
```
