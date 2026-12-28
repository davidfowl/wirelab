# Can the watch request one wake when it skips a timer?

Local rule for #303. Keep unfinished requests, uploads and closing
connections out of idle selection. Protect ordered responses and
announced handover (RFC 9112 §§9.3.2 and 9.6). Keep every original
admission threshold and failure. No additional workers or slots.

Try the [quiet table](quiet_table.md) on the current
[reply build](reply_spare.md). When the watch sees a full grouped
room and zero local candidates under the table mutex, suppress the
pressure poll and its timer. Arm one request for notification in the
same critical section. The next worker that parks an idle guest
consumes it under that mutex. Check the waiting flag and ring the
existing bell after unlocking. Keep the original vacancy, deadline,
completion and shutdown wakes. When the timer is armed, repeatedly
dispatching and returning the only idle guest should require zero
additional calls to the bell. A partial head must never consume the
request. Preserve the prefix publication shortcut.

Check this on the emitted native transitions and challenge lost
and redundant wakes. Check full and uneven reuse, first idle,
pipeline and public admission. Keep both orders of the original
split workload with eight workers and eight slots, separating
process CPU and peak server RSS from client timing. No throughput
or promotion decision.

## Isolate the time with no candidate

In a separate control, park eight partial requests with a G after
each GET, then queue one complete GET. Let the first 50 ms pass
to allow the initial listener detection. Measure process CPU over
the next 200 ms with no new bytes. Expect less server work than
the unarmed reply build. Check no socket became readable before
the first final suffix, complete the first GET and require its EOF,
check the waiter before one second from connect start and finish
all seven others. Alternate builds and use one, two and four watches.
This isolates a deliberate pause and cannot rank throughput.

[Forward](armed-held.jsonl) and [independent reverse](armed-held-reverse.jsonl)
each passed all six [checks](held_prefix.py). All 12 runs recorded
an announced close for the first client and verified the waiter
in 351–353 ms. During
the pause the server used less CPU in every pair. These are process
clocks over the pause, including all threads. They cannot attribute
the difference to one thread or distinguish the effects of suppressing
the timer and coalescing notifications. The client performs no work
by design during this interval. RSS is the server high water mark.

| Order | Watches | Server ms before / armed | Client ms before / armed | RSS KiB before / armed |
| --- | ---: | ---: | ---: | ---: |
| Forward | 1 | 3.860 / 0.062 | 0.099 / 0.080 | 2544 / 2596 |
| Forward | 2 | 7.069 / 0.055 | 0.062 / 0.126 | 2696 / 2740 |
| Forward | 4 | 12.512 / 0.045 | 0.209 / 0.076 | 3020 / 3016 |
| Reverse | 4 | 8.222 / 0.042 | 0.056 / 0.082 | 3016 / 3016 |
| Reverse | 2 | 10.299 / 0.027 | 0.058 / 0.060 | 2752 / 2736 |
| Reverse | 1 | 3.593 / 0.041 | 0.076 / 0.081 | 2564 / 2552 |

## What could go wrong?

The [generator](armed_idle.py) records a Boolean under the same
lock as the candidate count. A first version consumed the request
when the count was nonzero. Reviewer admission_model identified a
case that still passed [full](armed-first-full.jsonl),
[uneven](armed-first-skew.jsonl), [first idle](armed-first-idle.jsonl)
and [public](armed-first-gates.txt) tests. A poll returned for an
unrelated reason. An idle refill bypassed the worker return path.
The next worker parked a partial head, saw a nonzero count from the
refill and consumed the old request. This can request an unnecessary
wake. No lost request was demonstrated in that interleaving.

Require a count increase during that particular return. The
[native test](test_armed_idle.py) restores the old predicate and
fails on the partial return. It checks 40 returns after a snapshot
with an idle guest, an idle return after sleeping, and the post-lock
call guard. Socket effects and the clock scan are stubbed. Compare
[the bell check](test_bell.py) on the original quiet table. Neither
test establishes a real wake latency bound.

[Lean](ArmedIdle.lean) proves that at most one idle notification
is requested per snapshot, on the first increase after arming.
Its 108 decisions are checked against the emitted Blood predicates.
The [two-worker TLC model](ArmedIdle.tla) explored 2,440 states.
[Ten controls](test_armed_idle_model.py) broke the invariants. Five
witnesses include a delayed obligation still pending when a new timer
is active. The rule bounds new requests, not previous calls still in
flight. Assume serialized table updates, a sticky bell, coherent
flags and correct counts as in [QuietTable](QuietTable.lean).
A pending worker may be delayed arbitrarily. TLC checks coverage,
not eventual progress under the OS scheduler.
[Vigil](../../../../spec/vigil/refill_news.vigil) checked the
armed snapshot with a refill, a prefix and two idle returns in
120 states and caught both injected mistakes. No build marks were
judged.

## Does admission pass?

No. The corrected native example and store passed check and builds
with lint advice. [Full](armed-full.jsonl) and [uneven](armed-skew.jsonl)
passed 20/20 with 512 verified reuses each. Ordered heads covered
84 pairs and three EOFs, plus 384 interleaved replies. All six
[public and handover](armed-gates.txt) checks passed, and
[first idle](armed-idle.jsonl) admitted the waiter in 120–121 ms.

The original split gate passed only 14/24. The previous build had
17/24 on other schedules. Keep both failures. The isolated pause
result cannot predict the cost of repeatedly serving the clients.
The table below shows four launches per row. CPU and peak RSS are
medians, the wait is the worst verified waiter time in each group.

| Order | Watches | Passes | Wait ms | Server CPU ms | Client CPU ms | Peak KiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 1 | 1 | 1061.462 | 47.607 | 93.548 | 2702 |
| Forward | 2 | 1 | 1075.282 | 71.309 | 133.125 | 2840 |
| Forward | 4 | 1 | 1152.755 | 76.953 | 160.362 | 3128 |
| Reverse | 4 | 4 | 999.251 | 25.126 | 51.895 | 3096 |
| Reverse | 2 | 4 | 999.445 | 24.375 | 54.245 | 2806 |
| Reverse | 1 | 3 | 1015.306 | 28.291 | 59.131 | 2682 |

On [forward](armed-split.jsonl.gz), five misses were untraced and
the four traced misses [crossed](cutoff.md) at rounds 3, 21, 36 and
31. The worst wait had a first final attempt at 1106.199 ms and
another 46.557 ms until the waiter verified its reply. The
[reverse](armed-split-reverse.jsonl.gz) miss was untraced. Reviewer
rattle_watches independently rebuilt the same example. The initial
sparse checkout lacked Dispatch.lean during replay. Adding the
file and replaying the original capture confirmed the one miss.
The independent held control also replayed successfully after a
wrapper error. Neither capture was repeated.

## Repeat

Use the [native setup](natural_vacancy.md#repeat), an exclusive
timing lock, a fresh output directory and the prior [reply
example](reply_spare.md#repeat) at "$out/reply-example". Append
`--reverse` and choose fresh paths for both orders of the last
two commands. For offline replay omit `--capture` and binaries,
using the recorded paths. Both split orders exit 1.

```bash
m=bench.blood.current_refill.global_watch
pin=698e4b4a3014111ba8a9e1eca3cf1e1cc92c3a659a211beda49ff166d894ee33
python -B -m "$m.armed_idle" "$out/example" --example
python -B -m "$m.armed_idle" "$out/store"
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
python -B -m unittest "$m.test_armed_idle" "$m.test_armed_idle_model" "$m.test_held_prefix"
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.first_idle" "$out/idle.jsonl" --capture "$out/example" --armed-idle
taskset -c 0,1 python -B -m "$m.vacancy_gate" --armed-idle --binary "$out/example"
taskset -c 0,1 python -B -m "$m.held_prefix" "$out/held.jsonl" --capture "$out/reply-example" "$out/example"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --armed-idle --binary "$out/example" --split "$out/split.jsonl.gz"
```
