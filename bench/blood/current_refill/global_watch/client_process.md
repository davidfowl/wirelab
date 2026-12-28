# How much does sharing a Python interpreter change admission?

## Expected before the check

Keep the one-second admission rule in #303, RFC 9112 §§9.3.2 and
9.6 response order and closure, and the [same native Blood
example](guard_park.md). With eight workers and eight occupied seats
an active prefix rules out handing over that seat. The first possible
last suffix depends on 39 exchanges and 39 pauses of at least 30 ms.
With a 200 ms head start that leaves only 30 ms for everything else
through verification of the waiter.

Compare the original threaded driver with one Linux process per
incumbent. Include a synchronized thread start to distinguish the
start barrier from the change in interpreter sharing. Keep the [client code](../../../../tests/library/idle_slots.py)
including every original byte, verifier, close, reconnect, sleep and
the waiter. Check 328 incumbent replies per launch and grade the
actual waiter from start to verified reply in all three arms. No retries.
Use one, two and four watches once per arm and repeat independently in
reverse order. Keep CPUs 0 and 1 shared by both programs.

Separate interpreters might reduce time from send return to verification
when replies arrive together. They can also increase CPU cost, change
scheduling or delay starting the waiter. Report the actual lead of the
first finisher. Check whether it would still attempt in time with
exactly 200 ms of lead on the same observed path. Keep that calculation
separate from the gate. No change to the production server, admission
workload, original verdicts or release criteria.

## What changed

**Separate processes still missed four of six waits.** The ordinary
driver also missed four. The synchronized threads missed one.
The process arm had less excess sleep on the median first-finishing
path, yet spent more time waiting for checked replies. Changing how
clients run changes the result on the same server. These samples do
not isolate the cost of the interpreter lock.

[First](client-process.jsonl.gz) and [independent reverse](client-process-reverse.jsonl.gz)
orders on the same two CPUs. The rebuild at ba922084 matched the
[example pin](vacancy_gate.py). One wait per cell, in ms.
Every launch verified all 328 incumbent replies. Both replays exit 1.

| Order | Watches | Ordinary threads | Synchronized threads | Processes |
| --- | ---: | ---: | ---: | ---: |
| First | 1 | 991.944 | 990.723 | 993.233 |
| First | 2 | 1004.778 | 992.650 | 1010.728 |
| First | 4 | 996.662 | 1067.086 | 997.967 |
| Reverse | 4 | 1263.190 | 992.136 | 1014.915 |
| Reverse | 2 | 1043.713 | 993.845 | 1169.164 |
| Reverse | 1 | 1002.264 | 999.515 | 1149.541 |

Medians over six launches per driver. CPU is process time in ms,
peak is the server's high-water RSS in KiB. Client CPU includes setup,
fork, IPC and cleanup. Child CPU comes from the change in
`RUSAGE_CHILDREN` before the server is reaped. No other children
should exit in that interval. The affinity mask is required at
launch. The files cannot verify placement throughout the run.

| Driver | Server CPU | Client CPU | Peak | First send spread | Lead | Excess sleep | Sending | Reply | Tail |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Ordinary | 72.871 | 85.112 | 2832 | 1.741 | 203.983 | 14.356 | 3.310 | 16.366 | 1.525 |
| Synchronized | 46.080 | 58.124 | 2816 | 0.198 | 200.592 | 9.252 | 3.136 | 9.606 | 1.588 |
| Processes | 99.564 | 228.653 | 2818 | 5.615 | 201.130 | 5.514 | 3.741 | 24.829 | 4.591 |

The spread covers the eight first follow-up attempts. Lead is measured
from the first follow-up of the client that attempts its **last**
suffix first until the waiter starts. Excess sleep, sending and time
from send return to verification are each sums over that client's 39
preceding exchanges. The tail runs from that last attempt to the
verified waiter. All are elapsed ms. Medians do not add. The reply
and tail intervals include scheduling and server work.

In eight of nine misses every last attempt was late. Replacing each
client's actual lead with exactly 200 ms and taking a new minimum
kept the same eight late. [Lean](ClientLead.lean) checks the adjustment
for 144 observed paths and proves the bound when a path takes at least
1,200 ms from first to last follow-up. No scheduling prediction follows.

In the reverse four-watch process run the first final attempt came at
999.064 ms. A different client sent at 999.192 ms, returned from send
at 999.469 ms and verified a closing response at 1004.109 ms. The
waiter finished at 1014.915 ms. These clocks cannot date slot release.

## Can two announcements count as two retirements for one waiter?

[The driver](client_process.py) keeps the original §9.6 behavior.
After each closing reply the client verifies EOF and connects again,
even on the final turn. A new handshake can add another waiting client.
Among the 18 launches, three had two closing replies. In two the first
client had already reconnected before the second attempted its final
suffix. In the third, the first reply had been verified but the
reconnect had not yet been recorded.

[Ordering those events](test_return_order.py) in the 150 traced
launches from the [earlier audit](guard_park.md) found 34 with multiple
announcements. Before the second final attempt among those announcing
closure, the first had reconnected in 16 and verified its closing reply
in another 16. Two overlapped even at verification. A connected socket
might already have been accepted. The client records cannot count
pending arrivals or concurrent server claims. Keep the [stable
single-waiter checks](../README.md) separate.

## Checks and limits

The [executor](client_process.py) forks a single-threaded parent after
eight serialized initial replies. Each process drops all unrelated
client sockets before reporting ready. After all eight reports the
parent closes its copies and releases workers by separate messages.
A barrier releases the synchronized threads. The ordinary driver
still submits each job directly. Every waiter runs in a thread after
the original 200 ms sleep. Fork, copy-on-write, barriers, sequential
messages and thread start times differ. Each worker runs the original
request loop. The process arm merges its own row by initial port and
timestamps. Exceptional launches fail and may retain only an error
summary. This study does not replace the ordinary untraced gate.

[Eight live sockets](test_client_release.py) reached EOF with every
child still alive after closing its own endpoint. Retaining one
duplicate in the parent hid EOF until closing that copy.
[TLC](ClientRelease.tla) checked 13 states for two processes and
caught a retained parent or sibling copy and premature release.
[Vigil](../../../../spec/vigil/refill_news.vigil) checked 30 states
for one endpoint and rejected both copy mistakes. No build marks
were judged. The models omit failures, scheduling time and reconnects.
[Replay controls](test_client_process.py) reject missing replies,
changed driver order, duplicate clients, lost CPU, incorrect release
time and either wrong verdict across the one-nanosecond boundary.

## Repeat

Use the [native setup](guard_park.md#repeat) and the exclusive timing
lock. Run the two replays separately. For an independent capture
use another fresh destination and add `--reverse`.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
python -B -m "$m.guard_park" "$out/example" --example
python -B -m unittest "$m.test_client_process" "$m.test_client_release" "$m.test_close_paths" "$m.test_return_order"
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
taskset -c 0,1 python -B -m "$m.client_process" "$out/order.jsonl.gz" --capture "$out/example"
python -B -m "$m.client_process" "$d/client-process.jsonl.gz"
python -B -m "$m.client_process" "$d/client-process-reverse.jsonl.gz" --reverse
```
