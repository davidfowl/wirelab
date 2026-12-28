# Can one worker pass help to a different worker?

The [shared channel](relay.md) let a helper receive its own
successor hint. Keep four queue entries total and give each helper
a private one-entry inbox. Route a first hint from room i to helper
i. A helper can invite only its clockwise neighbor. A hint carries
the donor room and the same shrinking allowance as before. Even
an old hint can take work only in its donor room. No successful
message may be sent back to its sender. If an inbox is full or
closed, stop the chain, serve the popped guest and rely on the local
worker to finish remaining work. Never wait for space in an inbox.

Preserve RFC 9112 §9.3.2 order, the common listener, 512 total
slots for admission, eight request workers and the original per-poll
bounds. In the same one-shot witness, check the actual recipient
and sender and report overlapping helper intervals separately.
A busy neighbor may lose work-sharing opportunities even when other
inboxes have space. An absence of successor visits is a missed
witness. Keep all outcomes. This experiment changes only the
disposable four-watch store.

## Results

[The staged burst](route-marks.json) checked all 576 replies, but
recorded **no visit on a successor hint**. The only eight complete
helper visits came from worker two using a direct message for room
two. Replay returns 1. An unobserved successor may have been refused,
found no work, never run or fallen outside the window. These marks
do not distinguish the explanations. [A separate trace](receipts.md)
records accepted hints that reached a helper while the watch was away.

In an [independent rebuild](route-marks-review.json) at 5070120c,
admission_model obtained the same binary and checked all 576 replies.
Of 24 complete visits, eight came from worker one inviting worker two
to room one. Peak overlapping visits was one. The outer capture shell
reported exit 1 without an explanation. Separate replays of the saved
file by the reviewer and author returned 0. This establishes that a
successor can serve work. Neither capture shows helpers serving in
parallel, and the original miss remains.

For comparison, [the shared channel](relay-marks.json) recorded 81
helper visits on one worker, 49 from successors. In a [separate
checkout](relay-marks-review.json) scale_driver reproduced the same
binary at b641ea27 but observed 30 visits across three helpers, ten
from successors. Two visits overlapped in room three on different
seats. Scheduling changes the outcome even with the same binary.
Keeping a single child mark also passed the original consumption
check. It cannot prove completeness or identify an entire chain.
[The directed build](route_marks.py) checks both endpoints of each
observed message. It still lacks message identity and unsuccessful
send counts. No speed comparison follows from these staged bursts.

[Full](route-full.jsonl) and [uneven](route-skew.jsonl) admission
passed all 20 cases. One, two and four watches served the last of
65 arrivals in 216, 269 and 269 ms respectively. All 84 ordered
pairs, three EOFs and 384 interleaved replies passed. Keep both
designs experimental. Neither establishes the public split deadline,
all-active speed or an improvement on concentrated demand.

## Evidence and limits

[The generator](relay_route.py) keeps the original helper loop, room
argument and per-message budget. Only the channel endpoints, creation
and cleanup change in the unmarked store. The marked variant includes
the sender, with four reserved for the donor.
[Lean](RelayRoute.lean) shows the four-hop bound from [Relay](Relay.lean)
is tight. A fifth hop could return to the same worker. The theorem
assumes one recipient per inbox and one successor at most. It does
not bound concurrent service or scheduling delay.

[The compiled fixture](test_relay_route.py) checks all four edges in
the actual worker wiring against Lean. The emitted loop on real
one-entry channels serves 32 tagged guests in four sequential turns
starting at worker three. Replacing the wrap to zero with a self-send
or a skipped neighbor fails. With the next inbox already full or
closed, service still consumes exactly eight guests per hint. These
tests substitute a recorder for the application and omit cancellation.
The socket trace is a separate observation, with the miss above.

[TLC](RelayRoute.tla) explored 18,392 distinct states on four inboxes
with one publication per room, ordered closure, successful first pops
and maximal continuation. All [six mistakes](test_relay_route_model.py)
failed. A full inbox can refuse an offer even with three other entries
free. [Vigil](../../../../vigil/models/refill_news.vigil) checked the
wrap from three to zero against a competing donor and caught three
mistakes. These scenarios have no judged build marks. Neither model
establishes fairness, shutdown completion or worker utilization.

## Repeat

Use [the same setup](relay.md#repeat) and a fresh directory. The
instrumented invocation is one staged correctness check, with a
single reuse per socket after the staged GETs. Use separate commands
so a missed witness does not suppress later tests.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
pin=8159b6d76f526cbddc5b161c80b9990659822f02a87ce63e8bc79efaedc06a12
python -B -m "$m.relay_route" "$out/route"
python -B -m "$m.relay_route" "$out/marked" --marked
taskset -c 0,1 python -B -m "$m.route_marks" "$out/marks.json" --capture "$out/marked"
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/route"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/route" --sha256 "$pin"
done
python -B -m "$m.route_marks" "$d/route-marks.json"
python -B -m "$m.route_marks" "$d/route-marks-review.json"
python -B -m "$m.relay_marks" "$d/relay-marks-review.json"
python -B -m unittest "$m.test_relay_route" "$m.test_relay_route_model" "$m.test_relay"
vigil/bin/vigil check vigil/models/refill_news.vigil
vigil/bin/vigil mutants vigil/models/refill_news.vigil
```
