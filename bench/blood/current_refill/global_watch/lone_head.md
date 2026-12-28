# Does a lone partial request need an immediate helper?

Local #303 policy under RFC 9112 §9.3.2. The popped connection
stays with its worker, including the unfinished head. A Look is
only an invitation for another worker to pick up the watch. Test
omitting that invitation for a single continuation with no other
ready guest left in the watch. The current worker may take the
watch again as soon as service returns. Publish it with the same
nonzero clock before serving, so even a delayed handler leaves
the existing one-millisecond watchdog able to offer or take it.

Compare to [armed handover](armed_move.md). Change only the slow
pop that would offer a Look to a free worker. Require a single
report from this invocation of the poll loop, no remaining due
guests, a prior request, some head bytes, no upload or pending
reply, no large previous reply and no closing state. The fast path
and free count stay unchanged. There may still be unrelated jobs
in the channel and a new event can arrive immediately. No bound
on watchdog scheduling is implied.

Expect fewer notifications leading up to the final suffix.
Check one, two and four watches sharing eight workers and eight
slots on CPUs 0 and 1. Keep every original one-second admission
result, 328 ordered incumbent replies, both orders, the same 39
pauses before the final suffix, protected returns and the full
and uneven 512-slot checks. Separate CPU, RSS, client timing
and exchange time from the final handoff. Keep a slow handler
as a controlled risk. Do not use this to rank active traffic.

## Decision

Keep the current listener unchanged. Avoiding the helper message
worked mechanically but did not resolve admission. The split gate
passed **11/24** versus [12/24 previously](armed_move.md). Different
runs on the same workload cannot establish a speed difference.

Each row covers six cases. CPU is median process time, RSS the
highest server peak in KiB and times are ms.

| Order | Client trace | Under 1 s | Median wait | Max wait | Server CPU | Driver CPU | RSS |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [First](lone-split.jsonl.gz) | Off | 5 | 991.299 | 1022.113 | 25.531 | 44.421 | 3096 |
| First | On | 5 | 995.934 | 1002.242 | 31.505 | 55.676 | 3108 |
| [Reverse](lone-split-reverse.jsonl.gz) | Off | 1 | 1009.624 | 1083.027 | 56.410 | 98.728 | 3160 |
| Reverse | On | 0 | 1006.726 | 1019.980 | 42.267 | 81.769 | 3124 |

Five of seven traced misses were already late on all eight clients
at the first final suffix attempt. The other two illustrate why
we need the actual closing reply. With one watch, client 7 sent
first at 998.770 ms. Client **6** verified the sole announced close
with just 16,832 ns left. With two watches, client 3 sent first
and verified the closing reply with 301,285 ns left. The waiters
finished at 1002.775 and 1000.156 ms. Neither recording establishes
the server's release time. The other six misses lack client clocks.

## What happened before the suffix

The [generator](lone_head.py) records the number of reports just
before `welcome` consumes them. An inherited batch starts with
zero reports. The marked variant also records the guard inputs
on each completed visit or offer decision, using the room and
publication number to track the invitation. A channel visit has
no pop decision. [Replay](lone_replay.py) checks the decisions
against [Lean](LoneHead.lean), matches successful sends one to one
with consumption and joins worker clocks to all 329 replies per
marked launch. The added sampling can itself affect timing.

In the marked [first](lone-clocks.jsonl.gz) and
[reverse](lone-clocks-reverse.jsonl.gz) runs the worker skipped
476 of 563 potential invitations across 1,872 follow-ups in
rounds 1–39. Of the 87 sent, 35 recipients took that publication,
42 messages were drained by a watch holder, six recipients took a
newer publication and four found none. The skipped messages tell
us how the branch executed. They cannot predict how many wakes
would have happened on the reference build.

All six marked waits missed. With the original client clocks and
no server markers in the same diagnostic, two of six passed. These
are separate from the 24 split cases. Below, sleep is excess over
39 requested pauses for the earliest final sender, reply sums
send completion to verification for those exchanges, and tail runs
from first final attempt to verified waiter. The last column is
the earliest attempt over **all eight** if we remove the entire
interval from worker call through output preparation on the first
39 exchanges, holding the other durations fixed. Times in ms.

| Order | Watches | Skips | Sleep | Reply | First attempt | Tail | Without worker interval |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 1 | 75 | 22.260 | 15.164 | 1017.398 | 12.303 | 1014.524 |
| First | 2 | 74 | 31.606 | 52.010 | 1036.212 | 2.267 | 1029.267 |
| First | 4 | 58 | 31.913 | 9.774 | 1019.182 | 3.512 | 1016.522 |
| Reverse | 4 | 113 | 81.192 | 139.092 | 1205.737 | 11.297 | 1176.861 |
| Reverse | 2 | 88 | 17.663 | 47.167 | 1037.441 | 3.149 | 1020.616 |
| Reverse | 1 | 68 | 25.887 | 92.299 | 1118.137 | 33.976 | 1092.231 |

This calculation leaves the first attempt late in all six. The
worker interval excludes time from the client's send attempt to
the watch calling the guest, the actual write and client verification.
The reverse four-watch case still reaches 1037.604 ms even with
all exchange time removed. None of these calculations changes a
deadline verdict or accounts for different scheduling on another build.

## What if the worker stops making progress?

[Hold](lone_hold.py) forces the cost estimate to 50,001 ns and
pauses the worker for 200 ms before serving a skipped continuation.
One watch, two established clients. The second client sends a GET
after the hold starts. A [wire check](lone_peer.py) verifies both
replies and a subsequent GET on each original connection. With the
normal watchdog the second reply took 0.391 ms. Changing only
watchdog eligibility from 1 to 500 ms delayed it to 200.490 ms,
past the first worker's resumption. This is one controlled schedule.
The [marks](lone-peer.jsonl) do not identify the waking thread.

The [millisecond projection](lone-peer-ms.trace) missed the
counterexample. Resumption at 200.114146 ms and verification at
200.584525 ms both became tick 200. The [nanosecond trace](lone-peer.trace)
preserves their order and [Vigil](../../../../spec/vigil/refill_edge.vigil)
rejects the delayed variant. The regression retains both outcomes.

The [native fixture](test_lone_head_native.py) drives the emitted
watch loop and actual channel with scripted reports and clocks.
It checks 32 decisions plus a nonempty queue boundary and catches
seven altered builds. [TLC](LoneHead.tla) explored 208 states with
one new readiness event and one waiting helper, assuming a successful
watchdog offer when free. Five reachability witnesses include
a three-ms delay despite eligibility. Five mutants violate the
publication, guard or worker accounting rules. These checks do
not guarantee scheduling, poll delivery or shutdown progress.

## Other checks and reproduction

All 24 [first](lone.jsonl) and [reverse](lone-reverse.jsonl)
handover cases across both builds passed, including 12 announced
returns and 168 survivor replies. The [first idle](lone-idle.jsonl)
and six [public and handover](lone-gates.txt) checks passed.
At 512 slots the store passed [12 full](lone-full.jsonl) and
[eight uneven](lone-skew.jsonl) cases with 512 subsequent GETs
each. Worst wait with 65 queued was 331.323 ms. The store also
verified 84 ordered pairs, three EOF cases and 384 interleaved replies.

Use the [armed setup](armed_move.md#repeat) and fresh paths under
the timing lock. Reviewer rattle_watches independently built both
example binaries from 028ac85c plus the generator, matched both
pins and ran the reverse captures. Add `--reverse` to both clock
commands, handover and split with fresh paths. The clock and split
replays each exit 1 in both orders.

```bash
m=bench.blood.current_refill.global_watch
pin=b703c314a6cc7451ce84f89d333799872ee5f8ad6b30debf238dd26cc0bda672
python -B -m "$m.armed_move" "$out/base"
python -B -m "$m.lone_head" "$out/example"
python -B -m "$m.lone_head" "$out/marked" --marked
python -B -m "$m.lone_head" "$out/store" --store
python -B -m "$m.lone_hold" "$out/hold"
python -B -m "$m.lone_hold" "$out/late" --late
taskset -c 0,1 python -B -m "$m.lone_peer" "$out/peer.jsonl" --capture "$out/hold" "$out/late" --trace "$out/peer.trace"
model=spec/vigil/refill_edge.vigil
"$VIGIL" check "$model"
"$VIGIL" mutants "$model"
"$VIGIL" judge "$model" "$out/peer.trace" --unit ns
taskset -c 0,1 python -B -m "$m.first_idle" "$out/idle.jsonl" --lone-head --capture "$out/example"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --lone-head --binary "$out/example"
taskset -c 0,1 python -B -m "$m.move_aligned" "$out/wave.jsonl" --lone-head --capture "$out/base" "$out/example" --trace "$out/wave.trace"
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
python -B -m unittest "$m.test_lone_head" "$m.test_lone_head_native" "$m.test_lone_head_model"
taskset -c 0,1 python -B -m "$m.lone_capture" "$out/clocks.jsonl.gz" "$out/example" "$out/marked"
python -B -m "$m.lone_replay" "$out/clocks.jsonl.gz"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --lone-head --binary "$out/example" --split "$out/split.jsonl.gz"
```
