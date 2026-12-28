# Hand one ready connection to each helper

[Room hints](fanout.md) reached four helpers but yielded zero visits in
both staged bursts. For the same disposable four-watch store, test a
local dispatch policy. Preserve RFC 9112 §9.3.2 ordering by moving the
whole connection, including its buffered input. One owner at a time.

After taking its own guest from a quick batch, the donor tries one
ready guest per target while it still owns the watch. On full or closed,
restore that guest to the top of the same stack before continuing.
An accepted guest belongs to the inbox, then the receiving worker.
Serve it before trying up to seven more pops from the same room. Drain
any remaining inboxes after joining at teardown. No waiting for capacity,
forwarding, new threads or extra connection slots. Keep four one-entry
inboxes, four donors and four helpers. Keep the earlier witness of two
overlapping helper visits for one publication, plus check that accepted
transfers have matching first visits. Retain a missed witness.

This choice can delay a guest behind a busy or descheduled helper.
There is no recall. Test actual dispatch before considering the cost
of moving a larger packet or changing the listener.

## What changed on the wire

All [four accepted transfers](direct-marks.json) reached the right
helper and seat. Only four of 16 offers succeeded. Rooms zero and two
each reached two helpers. The other rooms found no space. All four
visits fell inside the staged burst. None borrowed a second guest.
Each helper started 0.746–1.766 ms after its donor began the offer,
including channel and scheduling time. All 576 replies checked.
**Peak overlap was one**, so the original witness still exits 1.
The difference from [room hints](fanout.md) is that a late helper now
has one guest it can serve even after the donor drains the watch.

At af9f811a admission_model rebuilt both binaries from a clean archive,
matched both hashes and replayed the 20 saved admission cases.
[One independent burst](direct-marks-review.json) checked another
576 replies. Eight of 12 offers reached first visits on four workers.
Rooms two and three sent four guests each. Room zero offered the same
seat four times without success. Again no borrowed visits and no
overlap. Both captures exit 1. The reviewer also found that individually
disjoint visits could mask two interleaved packets on one worker.
Replay now rejects a return to a previous packet.

[Replay](direct_marks.py) joins the seat on each accepted send to the
first visit. It checks the next attempt after refusal offers the same
seat and that an accepted seat leaves the batch. It maps that visit to
attempt zero in the [original checker](fan_marks.py). The printed
remaining depth for that attempt is a placeholder zero. There was no
watch pop by the receiver. A later borrowed visit would carry an actual
depth. Whole missing publications, trailing lost marks and a wrong
final restoration can escape this trace. Staging and logging change
scheduling. Overlapping wall intervals can include preemption.

### Where this applies

A room hint requires publication **before** sending, so a receiver can
pop under the aside mutex. That Vigil scenario still applies to hints.
A transfer carries the removed guest. A fast helper can finish it before
publication and miss the next pop. A slow helper can leave its guest
waiting. The [earlier floating-worker diagnostics](README.md#can-one-room-use-workers-from-the-whole-listener)
already saw helpers overlap under a different workload. These staged
results do not establish that direct transfer improves those workloads.

Native Rattle takes a different path. [Room::work](https://github.com/davidfowl/wirelab/blob/6066a50577f441f6b3ba6a6f8c34fe7099896647/src/rattle/src/room.rs#L735-L775)
waits for one event at a time. [Room::take](https://github.com/davidfowl/wirelab/blob/6066a50577f441f6b3ba6a6f8c34fe7099896647/src/rattle/src/room.rs#L840-L847)
takes the connection under the owner lock. Even the
[neighbor experiment](https://github.com/davidfowl/wirelab/blob/6066a50577f441f6b3ba6a6f8c34fe7099896647/bench/scale/rattle_ready_helper/helper.patch#L132-L156)
takes and serves it directly. There is no equivalent private stack
to split there. This comparison is from source.

## Admission and reuse without marks

The guarded [floating store](floating.py) is built from the same
pinned source as the hints experiment. Only four watches use transfers.
These trials isolate dispatch and do not include the later
[vacancy](natural_vacancy.md) or [prefix](prefix_mirror.md) changes.
All [12 full](direct-full.jsonl) and [eight uneven](direct-skew.jsonl)
cases passed, each with 512 checked reuses. The native checks also
passed 84 ordered pairs, three EOFs and 384 interleaved replies.

For 65 newcomers, each time column below is a separate maximum in ms.
Serial connects have no intended dispatch clock. Connect to send
includes client work. Send to verification includes the verifier's
scheduling. CPU is process time across the whole newcomer phase.
Memory shows PSS snapshots in KiB.

| Watches | Connect to send | Send to verification | Whole exchange | Server CPU ms | PSS before / after |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 0.914 | 330.406 | 330.637 | 21.938 | 2498 / 2498 |
| 2 | 3.336 | 287.050 | 287.194 | 15.330 | 2638 / 2638 |
| 4 | 0.190 | 271.429 | 271.536 | 20.381 | 2666 / 2682 |

One order on local loopback gives no throughput ranking or bound on
busy-client progress. Keep [the earlier misses](receipt_budget.md)
and the shipping listener unchanged.

## How far the checks reach

- [Lean](DirectGuest.lean) proves there is still a guest for every
  planned offset after the donor takes one, assuming each earlier
  offer consumed at most one. The [native test](test_direct_guest.py)
  runs the generated fan, real channels, pop and restoration on linear
  numbered guests. It checks all 16 acceptance masks with full and
  closed refusals separately. Discarding either returned guest fails.
- [TLC](DirectGuest.tla) visited 27,074 distinct states for rooms
  zero and three with batches of 8 and 32. Private pop through
  restoration is one transition. Four boxes close in order. One
  helper can model seven further serialized visits. The [controls](test_direct_guest_model.py)
  reach five witnesses and reject seven faults including an extra
  visit and cleanup before join. No later batches, cancellation,
  fairness or timing guarantee.
- [Vigil](../../../../spec/vigil/refill_news.vigil) model checked
  90 states for two donors, one slot and one receive. The count
  catches dropping a refused guest or keeping an accepted one.
  A count alone cannot detect a substitution. No Vigil judge
  connection is claimed.

## Repeat

Use the [fanout setup](fanout.md#repeat), native tools and TLC_JAR.
Use fresh destinations and exclusive loopback for each capture.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
pin=e7474f028ebb640719233ef164bad6f3a364b780caf16872ecf86499a971d2fc
python -B -m "$m.direct_guest" "$out/store"
python -B -m "$m.direct_guest" "$out/marked" --marked
python -B -m unittest "$m.test_direct_guest" "$m.test_direct_guest_model" "$m.test_fanout"
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
  python -B -m "$m.$task" "$d/direct-$task.jsonl" --sha256 "$pin"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.direct_marks" "$out/one.json" --capture "$out/marked"
python -B -m "$m.direct_marks" "$d/direct-marks.json"
python -B -m "$m.direct_marks" "$d/direct-marks-review.json"
```
