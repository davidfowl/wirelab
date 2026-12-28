# Can a quiet Blood watchdog spend fewer wakes on the same requests?

Local #303 policy and RFC 9112 §§9.3.2 and 9.6. Preserve incomplete
heads and ordered replies, announce a close and keep the ninth verified
response strictly below one second. Use [the fixed host](current_main.md)
at 01cef42a. A positive watch stamp still requires the one millisecond
watchdog check, offer and takeover. On zero, skip the unnecessary
clock sample and use the existing [immediate sleep protocol](guard_park.md).
Keep both rechecks after arming, the sticky publication and stop
wakes, and the independent first-idle wake of the admission watch.

Expect fewer waits on a quiet split workload. Count kernel waits and
wake writes separately on the actual builds. Earlier sleep may require
more writes. Keep tracing out of the ordinary comparison. Compare both
orders, with one, two and four watches, eight workers total and a
fixed sum of 128 MiB of pending reply targets. Include admission with
full and uneven rooms at 512 total slots. Retain every failure and
run the previous deliberate errors against this build.

## Fewer poll calls, still late

The quiet host passed [four of twelve](idle-guard-split.jsonl.gz)
in the first order and [three of twelve](idle-guard-split-reverse.jsonl.gz)
on an independent rebuild by rattle_watches. Four ordinary and three
traced checks passed. The earlier fixed host passed three of 24.
These were separate runs under different schedules. Keep the change
experimental. It does not resolve admission.

In seven of nine traced failures **no owner had attempted the last
request fragment by the deadline**. In the remaining two the first
attempts were at 999.891 and 998.813 ms and the waiter verified at
1001.708 and 1001.308 ms. The server cannot discard incomplete
requests to admit a ninth client. The eight untraced failures have
no intermediate clocks.

| Watches | Pass | Wait median / worst | Server CPU | Client CPU | Peak KiB | Excess sleep | Earlier exchanges | Tail |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 2/8 | 1004.757 / 1025.557 | 33.089 | 68.416 | 2716 | 11.683 | 22.510 | 1.313 |
| 2 | 1/8 | 1004.727 / 1027.554 | 39.609 | 76.152 | 2852 | 13.537 | 22.124 | 1.626 |
| 4 | 4/8 | 999.971 / 1044.673 | 41.207 | 74.133 | 3136 | 9.756 | 16.271 | 1.666 |

Times in ms, CPUs 0 and 1 shared. CPU medians and maximum RSS cover
all eight launches per row. The final three columns are separate
medians over the four traced runs. Follow the earliest final sender,
count excess over requested sleeps, sum its first 39 exchanges and
time the final attempt through waiter verification. Both exchanges
and tail include scheduling and both endpoints.

In a separate [call count](guard_calls.py), eight peers each sent
a GET and the first byte of the next request, then completed twelve
more rounds with 30 ms gaps. All 104 replies and 104 send calls
checked in each launch. Compare fixed → quiet for [both](idle-guard-calls.jsonl)
[orders](idle-guard-calls-reverse.jsonl).

| Watches | Waits | Writes | Reverse waits | Reverse writes |
| --- | --- | --- | --- | --- |
| 1 | 116 → 48 | 17 → 18 | 103 → 67 | 13 → 21 |
| 2 | 196 → 91 | 26 → 29 | 197 → 104 | 26 → 32 |
| 4 | 380 → 211 | 49 → 63 | 412 → 175 | 49 → 53 |

Linux strace counts the epoll wait family and write across the
whole server including startup and teardown. It cannot attribute
every write to a wake. The send count control assumes one complete
send per small reply. Tracing perturbs scheduling. These numbers
support no throughput or latency ranking.

All [six public and handover checks](idle-guard-gates.txt) passed.
At 512 slots all [12 full](idle-guard-full.jsonl) and [eight uneven](idle-guard-skew.jsonl)
cases passed, with a longest full-table wait of 331.747 ms.
The store verified [561 replies](idle-guard-bodies.txt). These small
replies leave pending-credit exhaustion untested. The [reuse checks](idle-guard-reuse.jsonl)
on CPU 0 completed 1,988 crowded and 6,144 fixed-count exchanges
without loss or cuts. The shared body target and sum of pending
reply targets each remain 128 MiB.

## What the checks cover

[Lean](GuardPark.lean) shows that substituting zero for the clock
on an empty turn preserves the selected action, assuming no counter
overflow. The [native checks](test_idle_guard_native.py) from
blood_hot compare generated compiler inputs with the fixed example
and execute the emitted predicates on twelve Lean vectors. Only
guard_open changes. The clock and timer effects are stubbed there.
The separate real poll fixture forces publication and stop races
on one thread with a 100 ms cap. It counts zero startup timers
instead of four. All seven changes failed as intended, including
an unconditional clock read, a strict timer comparison, dropping
the timer, restoring delayed sleep, losing either recheck or
suppressing the publication wake.

The [same TLC model](guard_park.md) covers one guard, two publications,
retakes and shutdown. Progress assumes sticky wakes and weak fairness.
Retain the unfair counterexample. The [Vigil sleep scenario](../../../../spec/vigil/refill_news.vigil)
explores 160 states and catches late arming and trusting a stale zero.
Only the [deadline](../../../../spec/vigil/refill_edge.vigil) has
observed marks here, from all twelve traced runs. No internal sleep
marks, wall-clock guarantee or release qualification follow.

## Repeat

Use the [fixed build setup](current_main.md#repeat), a fresh output
directory, Linux strace and the same timing lock. Set fixed to
the fixed example path. Rebuild the quiet example in a fresh
directory for the second order. Repeat guard_calls and the split
capture with --reverse and new output paths. Both saved split
replays exit 1. The tests require those failures.

```bash
m=bench.blood.current_refill.global_watch
pin=42c0205824b3a2d8b5eba2d1da30e022c5d68ceaf06f01cc55e2f2e832395f34
python -B -m "$m.idle_guard" "$out/example"
python -B -m "$m.idle_guard" "$out/store" --store
taskset -c 0,1 python -B -m "$m.vacancy_gate" --idle-guard --binary "$out/example"
for t in full skew; do
  taskset -c 0,1 python -B -m "$m.$t" "$out/$t.jsonl" --sha256 "$pin" --capture "$out/store"
done
for t in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$t" "$out/store" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.armed_reuse" "$out/reuse.jsonl" --capture "$out/example" --policy quiet
taskset -c 0,1 python -B -m "$m.guard_calls" "$out/calls.jsonl" --capture "$fixed" "$out/example"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --idle-guard --binary "$out/example" --split "$out/split.jsonl.gz"
```

Offline checks require Blood, Lean, TLC and Vigil.

```bash
"$VIGIL" check spec/vigil/refill_news.vigil
"$VIGIL" mutants spec/vigil/refill_news.vigil
python -B -m unittest "$m.test_idle_guard" "$m.test_idle_guard_native" "$m.test_guard_park" "$m.test_guard_park_model" "$m.test_current_main"
```
