# How early can a busy room reach spare workers?

[The watch experiment](guard_stamp.md) saw every absent first attempt
follow a transfer with no guests ready. Waiting for a helper to wake,
take a guest and forward a hint can consume most of a small batch.
Try the original [floating worker](README.md#can-one-room-use-workers-from-the-whole-listener)
with four one-entry inboxes instead of one four-entry inbox. Give the
local worker all send decisions. Leave the watchdog, local take, helper
pop and application unchanged from that floating control.

On one quick publication, starting at the room's own inbox, address
a distinct helper clockwise per eight ready guests, capped at four
attempts. Skip a full or closed target immediately and still try any
remaining targets. No further sends from a helper. Each message
carries only a room. Keep eight pop attempts per hint. A helper can
miss the batch entirely or serve later work from the same room.

Keep eight request workers, four watches, total capacity 512 in the
admission fixtures, and RFC 9112 §9.3.2 reply order. Require actual
overlap of complete visits on distinct workers for one room in a
single staged correctness burst. Count attempts and missed first
pops separately. Keep any missed witness. Timing and diagnostic
writes can change who gets work.

## What happened

[One staged burst](fan-marks.json) verified all 576 replies, but
**zero complete helper visits**. Four inboxes accepted 4 of 16
offers. The first attempts were 4.894–5.274 ms after the respective
send attempts. All found the watch away. Room two reached helpers
two and one, despite refusals at three and zero in between. Room
three reached helpers three and zero. Rooms one and zero found
every inbox occupied or closed. Keep the missed witness, exit 1.

At 430da749 admission_model independently compiled the same marked
executable and ran [one more burst](fan-marks-review.json). All 576
replies passed again. Four of 16 offers were accepted, all with an
absent watch on the first attempt, 1.036–1.344 ms after send start.
Rooms zero and two filled the inboxes. No helper visit was observed
in either run. All 16 offers started before the first completed pop
in each. Review also found that reversing two send timestamps could
pass. Replay now checks nondecreasing start times by target offset
for each publication. File order across workers is irrelevant.

An offer accepted by the channel does not tell us when the consumer
runs. An interval here starts immediately before try_send and ends
just after the pop attempt. It includes scheduling, channel work and
mutex contention. There is no breakdown of that interval. The older
[transfer tags](guard_stamp.md) ran on a different binary. They
cannot identify the holder in this run.

The [instrumented variant](fanout.py) adds a sequence local to the
donor, a send timestamp and the offset to the packet. The first
attempt reports the depth after a successful pop, zero for an empty
watch and 129 for no watch on failure. [Replay](fan_marks.py) joins
by room, serial and offset. It checks delivery to the intended worker,
successful send before use, contiguous attempts and no overlapping
visits by a worker or on a seat. All send and first-pop marks count
across setup, burst and reuse. Require two complete visits for one
publication to overlap inside the staged interval. Overlap includes
preemption. Unobserved sends and missing trailing observations limit
the check. A single staged run with two CPUs cannot rank throughput.

## Checks on unmarked code

All [12 full](fan-full.jsonl) and [eight uneven](fan-skew.jsonl)
admission cases passed with 512 reuses apiece, as did 84 ordered
pairs, three EOFs and 384 interleaved replies. Only four watches use
direct offers. With 65 newcomers, times in ms are independent maxima
including client scheduling. As in [the prior check](local_pop.md),
these are serial submissions without a target dispatch clock.

| Watches | Connect through send | Send to checked reply | Whole exchange | Server CPU ms | PSS KiB before / after |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 2.740 | 320.537 | 320.600 | 13.852 | 2482 / 2482 |
| 2 | 0.194 | 328.443 | 328.462 | 89.384 | 2554 / 2622 |
| 4 | 0.342 | 275.237 | 275.321 | 14.872 | 2586 / 2586 |

[Lean](Fanout.lean) proves the limit, distinct destinations and
coverage at 32 or more ready. [Native checks](test_fanout.py)
exercise the emitted fan function with 40 Lean vectors and the
actual arguments passed to each donor. A full queue followed by a
closed one still allows a later send. Repeating a destination,
breaking after a refusal and changing the stride fail. The first
build tried to move borrowed channels into a struct and failed the
compiler's live_view check. Pass borrowed channels individually.

[TLC](Fanout.tla) checked 5,192 states, one publication each from
rooms zero and three, with competing sends, consumption and ordered
closure. The [controls](test_fanout_model.py) catch eight mistakes.
[Vigil](../../../../vigil/models/refill_news.vigil) checks the three
offers from room three racing room zero. The first early-stop mutant
also skipped local service and failed two properties. The isolated
mutant still serves its guest, so only the missing send fails. No
judged build marks. The model has no scheduling guarantee, repeated
publications from one donor or proof of successful service. Keep all
experiments off the shipping path. Split timing and speed remain open.

## Repeat

Use [the native setup](relay.md#repeat) and [the pinned #373 modules](README.md#repeat-the-worker-and-demand-comparisons)
on PYTHONPATH with fresh destinations. Run
witnesses separately. Both an unsuccessful capture and a replay
with no overlap must remain visible.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
pin=42800eef59fa9245a521fcf5a41965dd4f5a3e885fe8f5a8bb62c39fd219bb6b
python -B -m "$m.fanout" "$out/fanout"
python -B -m "$m.fanout" "$out/fan-marks" --marked
python -B -m unittest "$m.test_fanout" "$m.test_fanout_model" "$m.test_floating"
vigil/bin/vigil check vigil/models/refill_news.vigil
vigil/bin/vigil mutants vigil/models/refill_news.vigil
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/fanout"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/fanout" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.fan_marks" "$out/one.json" --capture "$out/fan-marks"
python -B -m "$m.fan_marks" "$d/fan-marks.json"
```

Replay the independent capture with `python -B -m "$m.fan_marks" "$d/fan-marks-review.json"`. It returns 1.
