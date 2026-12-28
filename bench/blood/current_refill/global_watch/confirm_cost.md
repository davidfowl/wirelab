# Should one long visit change dispatch for the room?

Keep the [armed handover](armed_move.md) and #303 admission policy.
Preserve the oldest eligible choice, both observations of pressure,
final read, unfinished requests, eight total slots and workers,
RFC 9112 §§9.3.2 and 9.6 reply order and close, one-second wait
through verification and the 1 ms watchdog. Use one, two and
four watches on CPUs 0 and 1.

Blood uses elapsed service time, including descheduling, to decide
whether to send work to another worker. A single expensive visit
can switch the whole room to slow dispatch. Test limiting a jump
from below 50,000 ns to above it. Publish exactly 50,000 in that
case. The threshold itself remains quick. Keep the 400,000 ns
sample cap and existing integer averaging. A following sample
of 50,008 or more with that estimate switches to slow. A cheaper
one can take the estimate back below the threshold. A concurrent
worker can still overwrite the estimate.

Expect fewer slow dispatches following isolated stalls. The risk
is asking for help later on a genuinely slow handler. Check the
actual updates separately from the original admission timings.
Retain every miss, including ordinary uninstrumented launches.

## Decision

**Do not adopt.** The original split deadline passed 12/24,
the same count as [before](armed_move.md). These are separate
measurements. All six traced misses exhausted the budget before
any client tried the final suffix. In three reverse misses even
the shortest client path counting only measured pauses less its
actual lead was already too long. No dispatch rule at the last
suffix can recover that time on these schedules. Earlier server
work can affect later scheduling.

[First](confirm-split.jsonl.gz) and [independently rebuilt reverse](confirm-split-reverse.jsonl.gz).
Six launches per row. Median wait, worst wait and median server
and client CPU in ms. Peak server RSS in KiB.

| Order | Client trace | Pass | Median | Worst | Server CPU | Client CPU | Peak |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First | Off | 3 | 1024.025 | 1153.008 | 64.058 | 103.111 | 3128 |
| First | On | 4 | 998.757 | 1021.912 | 36.469 | 75.164 | 3100 |
| Reverse | Off | 3 | 1052.572 | 1335.800 | 69.930 | 117.023 | 3140 |
| Reverse | On | 2 | 1190.957 | 1346.623 | 180.839 | 271.602 | 3132 |

All six [public and handover checks](confirm-gates.txt) passed.
The longest quiet-owner wait was 964.2 ms. The store passed all
[12 full](confirm-full.jsonl) and [eight uneven](confirm-skew.jsonl)
cases including 512 reuses per case. With 65 newcomers the slowest
exchange took 329.541, 273.825 and 263.581 ms at one, two and four
watches. The same build checked 84 ordered pairs, three EOF cases
and 384 replies to interleaved requests. These are bounded admission
checks. There was no active throughput comparison.

## What the workers did

The [build](confirm_cost.py) changes only the value written by
`note_cost` on the plain candidate. Keep the relaxed load and
store. The [diagnostic](confirm_replay.py) logs the actual previous
estimate, raw time and published estimate alongside selected
[worker visits](look_turn.md). A visit with more than one request
would divide the sample by request count. Reject it in this replay.
Empty visits are recorded only with a notification. The estimate at
dispatch can differ from the one read after service.

[Forward](confirm-clocks.jsonl.gz) and [reverse](confirm-clocks-reverse.jsonl.gz)
recorded 1,998 updates. The new code clipped 117 jumps, including
115 on follow-ups 1–39. That does not imply 115 fewer messages.
All four columns following the watch count refer only to those
312 earlier exchanges per launch. The last two give the earliest
final sender's total excess sleep and time from send completion to
verification over 39 exchanges in ms. Both include scheduling.

| Order | Watches | Clipped | Quick pops | Channel jobs | Slow pops | Extra sleep | Replies |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 1 | 12 | 267 | 18 | 27 | 20.853 | 18.261 |
| First | 2 | 21 | 247 | 23 | 42 | 24.414 | 22.224 |
| First | 4 | 25 | 220 | 5 | 87 | 16.346 | 16.055 |
| Reverse | 4 | 19 | 209 | 0 | 103 | 9.616 | 12.290 |
| Reverse | 2 | 21 | 274 | 2 | 36 | 6.948 | 12.314 |
| Reverse | 1 | 17 | 299 | 6 | 7 | 10.828 | 13.284 |

All 3,948 replies in this diagnostic checked. Only 4/12 waiters met
the deadline. In reverse all three marked cases passed and all three
plain cases missed. Keep the separate uninstrumented results.

[Lean](ConfirmCost.lean) checks each update. With an estimate of
50,000, samples of 50,000 through 50,007 all leave it unchanged.
[Native tests](test_confirm_cost_native.py) exercise 80 pairs and a
second update. They catch removing the limit on a jump, including
equality on entry and changing the sample cap. [TLC](ConfirmCost.tla)
explored 9,096 states and caught three mutants. Two workers can
both read 30,000 before either publishes 50,000. Dispatch stays
quick despite two expensive samples. Reading the fresh estimate
on the second update instead gives 93,750 for a 400,000 ns visit.
The model interleaves atomic loads and stores with latest-value
reads. It cannot establish all relaxed executions or a time bound.

## A slow handler still needs the watchdog

The [controlled build](confirm_hold.py) seeds 30,000 and applies
a 400,000 ns sample before each dispatch decision. Use the returned
estimate directly in this control. Hold the first continuation for
200 ms. Start a second GET on another socket after observing the
hold. Require the second reply before the first resumes, then
verify reuse of both sockets. Delay watchdog eligibility to 500 ms
as a deliberate break. Neither build is a latency estimate for a
normal handler.

The [initial recording](confirm-peer.jsonl) failed the six-visit
check. The delayed build had five recorded visits for six checked
responses. Its second socket served requests two and three in one
visit and the diagnostic retained only the last head timestamp,
after the client verified request two. The [test](test_confirm_cost.py)
still requires rejection. Do not reconstruct the missing mark.

An attempted control quoted the separation flag inside the output
filename. This [additional unseparated observation](confirm-unseparated.jsonl)
recorded all six visits, with the second socket taking 1.584 ms
and 199.514 ms respectively. The first suite invocation reported
a missing file. Keep it separate from the intended control.

The [separate control](confirm-separated.jsonl) waits for the two
visit records **after both original replies are checked** and before
either reuse. With the normal watchdog the second client finished
in 1.520 ms during the hold. With the delayed watchdog it took
200.352 ms and missed the independent progress check. Replay
requires both outcomes. [Vigil](../../../../spec/vigil/refill_edge.vigil)
checks the [original timing order](confirm-unseparated.trace) and
the [separated order](confirm-separated.trace) in ns. It checks
progress during a hold, not cost arithmetic or wake latency.

## Repeat

Use the [armed build setup](armed_move.md#repeat), fresh paths,
Blood 0.0.19, exclusive timing lock and the same CPU placement.
The store and two hold controls are separate builds. Existing lint
advice remains. rattle_watches independently built the example and
marked host and ran reverse. admission_model supplied Lean,
blood_hot supplied the interleavings. For the other order append
`--reverse` to both split and clock commands with new output paths.
They return 1 with the recorded misses. Omit the binary inputs to
replay saved data. For the hold without the barrier omit `--separate`.
Keep the initial combined-visit rejection.

```bash
m=bench.blood.current_refill.global_watch
pin=e26f437ed1eaf37feddc28ac66ef2c501a48f155884b3f6d683182ff9db41854
python -B -m "$m.confirm_cost" "$out/example"
python -B -m "$m.confirm_cost" "$out/marked" --marked
python -B -m "$m.confirm_cost" "$out/store" --store
taskset -c 0,1 python -B -m "$m.vacancy_gate" --confirm-cost --binary "$out/example"
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
python -B -m "$m.confirm_hold" "$out/hold"
python -B -m "$m.confirm_hold" "$out/late" --late
taskset -c 0,1 python -B -m "$m.confirm_peer" "$out/peer.jsonl" --separate --capture "$out/hold" "$out/late" --trace "$out/peer.trace"
"$VIGIL" judge spec/vigil/refill_edge.vigil "$out/peer.trace" --unit ns
python -B -m unittest "$m.test_confirm_cost" "$m.test_confirm_cost_native" "$m.test_confirm_cost_model" "$m.test_lone_head" "$m.test_look_turn" "$m.test_armed_move"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --confirm-cost --binary "$out/example" --split "$out/split.jsonl.gz"
taskset -c 0,1 python -B -m "$m.confirm_replay" "$out/clocks.jsonl.gz" --capture "$out/example" "$out/marked"
```
