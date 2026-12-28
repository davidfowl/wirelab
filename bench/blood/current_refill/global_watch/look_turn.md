# Who takes the watch after a slow visit offers it?

In the [slot trace](turnover_seat.md), all eight missed waits were
late before any client attempted its last suffix. Look at follow-ups
1 through 39 on the same guarded Blood example, separately from
opening requests, last suffixes and waiter service. Preserve the
eight workers, eight slots, 30 ms pauses, all verified responses
in order (RFC 9112 §9.3.2), and the strict one-second deadline.

Local #303 rule. Popping a ready guest with a cost estimate above
50 µs and a free worker calls for a Look message after setting
the watch aside. A message is a hint. It transfers no connection
and gives no exclusive right to the watch. A worker holding it
can drain the message, or a receiver can try to take the same
publication, a later one, or find none. Count each outcome before
changing dispatch. Compare the ordinary guarded example and a
diagnostic on one, two and four watches in both orders.

Use a counter on the one watch in each room. Increment it on every
publication. Tag only this slow visit's Look with its room and turn.
Keep all other senders unchanged. A successful send must have
exactly one matching consumption in these runs. Preserve unpaired
records and fail replay on any unknown outcome. A failed send
must remain distinct. No throughput test or production change.

## What we learned

**460 of 695** slow notifications led to the receiver taking that
publication. A worker already holding the watch drained 222 messages,
12 recipients found no watch, and one saw a newer publication.
The [single pending hint trial](pending_look.md) tests whether
these notifications were still outstanding when the next worker
needed to send one.

Counts cover 312 earlier exchanges per marked launch. Quick and
slow describe the rolling cost estimate at dispatch, not the
measured duration of the current request. Channel jobs bypassed
the pop. Busy means the slow visit saw no free worker. The last
four columns account for the sends. No failed send or shutdown
drain appeared in these recordings.

| Order | Watches | Quick | Channel | Busy | Same | Held already | None | Newer |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 1 | 193 | 27 | 0 | 61 | 29 | 2 | 0 |
| Forward | 2 | 104 | 34 | 3 | 120 | 48 | 3 | 0 |
| Forward | 4 | 209 | 4 | 2 | 42 | 53 | 2 | 0 |
| Reverse | 4 | 210 | 11 | 13 | 51 | 26 | 1 | 0 |
| Reverse | 2 | 159 | 35 | 3 | 73 | 38 | 4 | 0 |
| Reverse | 1 | 137 | 33 | 0 | 113 | 28 | 0 | 1 |

In reverse one-watch, the notification for turn 218 preceded
a take of turn 219. The worker could have received the message
before or after the new publication. In 226 of 335 reverse
notifications the recipient even logged before the serving
worker logged the visit. Use room and turn, never line order.
Including opening and final requests, the waiter and 36 offers
on visits without a completed request, all 778 sends matched.

The [first order](look.jsonl.gz) passed 1/6 waits. Reviewer
rattle_watches rebuilt the diagnostic from 0b861247 and
[the generator](look_build.py), matched the digest and ran
[reverse](look-reverse.jsonl.gz), passing 3/6. All 3,948 replies
passed the HTTP checks. In seven misses no final suffix was
attempted in time. In the two-watch plain reverse run, the first
attempt was at 994.161 ms, a closing reply verified at 998.410 ms
and the waiter finished at 1001.965 ms. Keep that miss.

Each pair is plain / marked. CPU is process time per run, RSS is
peak server KiB. The last two columns sum the first final sender's
extra sleep and send-return through verified response intervals
over rounds 1–39 on the marked build. All times are ms.

| Order | Watches | Wait | Server CPU | Driver CPU | RSS | Extra sleep | Replies |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 1 | 1029.679 / 1013.842 | 79.981 / 53.416 | 118.611 / 81.493 | 2676 / 2792 | 20.881 | 16.481 |
| Forward | 2 | 994.809 / 1002.732 | 83.370 / 124.301 | 89.788 / 115.807 | 2836 / 2920 | 11.282 | 19.501 |
| Forward | 4 | 1077.456 / 1005.953 | 199.307 / 92.142 | 188.459 / 82.661 | 3136 / 3176 | 13.817 | 18.441 |
| Reverse | 4 | 976.405 / 991.787 | 267.034 / 70.146 | 295.623 / 57.993 | 3156 / 3160 | 10.078 | 10.720 |
| Reverse | 2 | 1001.965 / 1112.759 | 63.045 / 177.030 | 68.698 / 167.429 | 2828 / 2924 | 87.564 | 46.303 |
| Reverse | 1 | 1198.432 / 995.669 | 264.432 / 71.860 | 288.815 / 92.272 | 2712 / 2824 | 8.223 | 10.559 |

Even removing every interval from dispatch through preparation
of the response on each client's path leaves the earliest final
attempt too late on three of the four marked misses. This uses
[fixed timestamps](service.md). The result cannot predict how
a scheduling change affects earlier requests.

## Why count publications?

The watchdog can rewrite the time on the watch. As blood_hot
pointed out, the watch itself can advance before the slow worker
even sends its hint. The diagnostic counts every `set_aside` on
that linear watch. A successful tagged send has exactly one
outcome in [replay](look_turn.py). The next `take_up` from
`without_watch` identifies the publication. A `take_job` drain
has no such acquisition. Teardown is counted separately.
The [tests](test_look_turn.py) reject missing, duplicated and
backdated outcomes and keep the newer publication counterexample.

[Lean](LookTurn.lean) checks every receiver observation and proves
the identity rule assuming a fresh counter per room, no missed
increments and no wrap. [TLC](LookTurn.tla) explored 102 states
with one successful notification, one watch and up to four
publications. It reached a newer turn before send and after receipt
and caught five mutations. The model allows other workers to run
while the sender is delayed. Neither model establishes fairness
or identifies operating system thread wakes. A matching take
need not lead to useful work. The diagnostic adds logging outside
the cost sample, which can still change other workers' schedules.

## Repeat

Use the [native setup](natural_vacancy.md#repeat), Blood v0.0.19
and the exclusive timing lock. Choose a fresh output directory.
Append `--reverse` to capture and replay on the independent build
with a fresh filename. Use the archived paths to replay offline.
Both archived replays exit 1 on the unchanged deadline.

```bash
m=bench.blood.current_refill.global_watch
python -B -m "$m.build" "$out/plain" --example
python -B -m "$m.look_build" "$out/marked"
taskset -c 0,1 python -B -m "$m.look_capture" "$out/look.jsonl.gz" "$out/plain" "$out/marked"
python -B -m "$m.look_turn" "$out/look.jsonl.gz"
python -B -m unittest "$m.test_look_turn" "$m.test_look_turn_model"
```
