# Can a helper take two connections at once?

Local scheduling policy for #303. Only a quick batch may send a hint.
One hint may take at most eight visits from the published watch.
Try popping up to two guests under one aside lock, in the same order
as the one-at-a-time control. Always publish the remaining watch before
serving either guest. A helper must finish both visits on the original
listener. Do not wait for a pair to form.

Compare with the original floating helpers and pinned Hyper, with
100 active out of 1,000, concentrated and spread, in both orders.
Also check all-active demand at 100 and 1,000. Keep the [same gates](SCALE.md),
four dedicated workers and four helpers, slot and body budgets. Look
for a cost in exchange p99 if a busy guest delays its partner. Preserve
the public admission gates separately. Only this disposable store
uses the paired take.

## Result

Keep the single take. The [first order](pair-hot.jsonl) suggests
that pairing can reduce contention, but both independent reverse
orders failed validation on the single-take control. Even the
complete forward order lost the concentrated comparison to Hyper.

| Forward medians | Checked GET/s | Server µs/GET | Dispatch p99 ms | Exchange p99 ms | End PSS KiB |
|---|---:|---:|---:|---:|---:|
| Single concentrated | 89,677 | 11.50 | 1.75 | 1.46 | 3,117 |
| Pair concentrated | 111,143 | 11.62 | 1.44 | 1.68 | 3,121 |
| Single spread | 117,336 | 11.85 | 1.21 | 1.69 | 3,185 |
| Pair spread | 145,227 | 10.81 | 0.97 | 0.79 | 3,169 |
| Hyper | 112,375 | 10.21 | 1.12 | 1.43 | 11,888 |

The forward order verified 50,000 timed replies and 25,000 reuses.
Pairing won five of five concentrated rounds over single and two
over Hyper. Spread won four against each. The [first reverse](pair-hot-miss.jsonl)
failed the established-client check at round one concentrated and
the [full repeat](pair-hot-repeat.jsonl) failed at round three spread.
Each file has 24 other successful rows. Neither failure records
the phase, and the harness cannot establish whether an original
socket closed or a kernel table snapshot missed it. Keep both entire
orders disqualified. The independent rebuild by `scale_driver`
matched the published pin.

Under [all-active](pair-scale.jsonl) demand in [both orders](pair-scale-reverse.jsonl),
four watches beat Hyper in 3/6 pairs at 100 and 2/6 at 1,000.
At 1,000 the forward median was 123,332 vs 115,912 GET/s, but the
reverse was 110,633 vs 129,217. At 100 the forward CPU per GET
was 13.43 µs against Hyper's 8.42, and exchange p99 was 2.46 vs
2.14 ms. Both orders missed the shipping CPU check. All 792,000
timed replies passed. The [full](pair-full.jsonl) and [uneven](pair-skew.jsonl)
admission cases passed 12/12 and 8/8. All 84 ordered pairs and
three half-closes passed. The paired path applies only to four watches.

## What does the second guest wait for?

A [marked build](pair_marks.py) timestamps the start and end of
the first visit after unlocking. It emits one line after the second.
[Separate runs](pair-marks.jsonl) found 376 complete pairs in the
concentrated window and 260 spread. Median first visits lasted
7.982 and 7.842 µs. The maxima reached 185.153 and 146.496 µs.
These times exclude acquisition and the wait before the helper
starts the first visit. They include scheduling. They are neither
a latency limit nor an explanation of unmarked p99. A slow handler
can hold the second guest unavailable. Cancellation is checked once
per pair. No general-purpose change is justified.

[Lean](Pair.lean) proves the list partition and eight-visit bound.
[TLC](Pair.tla) explored 157 states with two helpers and one local
worker taking three guests. Copying, dropping, reversing and serving
under the lock all fail. The witness allows the third visit to finish
first. [Native checks](test_pair.py) extract the actual take and
`pop_due`, substitute tags for sockets and reject a missing or reversed
take. [Vigil](../../../../vigil/models/refill_news.vigil) checks the
hint budget and partner service. This is bounded model evidence.
Nothing proves shutdown, timing, compiled equivalence or fairness.

## Repeat

Use the [same pinned driver modules and exclusive timing setup](README.md#can-one-room-use-workers-from-the-whole-listener).
Set `single` to the original floating store. Use the following
candidate for [all-active](SCALE.md), full, skew and heads commands.
Keep marked launches separate. Add `--reverse` for a new order.
The recorded forward and both reverse replays return 1.

```bash
m=bench.blood.current_refill.global_watch
pin=a20c6a59841e35d3950f44aabe9261ab2d5ff1eeabf0dfe75287cdaaf085b8ae
candidate="$out/paired"
python -B -m "$m.pair" "$candidate"
python -B -m "$m.pair_marks" "$out/marked-pair" --build
taskset -c 0-3 python -B -m "$m.pair_marks" "$out/pairs.jsonl" --capture "$out/marked-pair" "$driver"
taskset -c 0-3 python -B -m "$m.pair_trial" "$out/hot.jsonl" --capture "$single" "$candidate" "$driver" "$hyper"
python -B -m unittest "$m.test_pair"
```
