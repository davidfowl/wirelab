# Where did requests for help stop?

The [routed experiment](relay_route.md) saw no successor visits and
then eight. Test the existing policy without changing the routing or
the number of guests served per message. In a disposable diagnostic
build, tag a publication with its room and a donor-local sequence.
Log each nonzero send with the sending helper (four for the donor)
and whether the inbox accepted it. A helper that tries to pop for the
first time should find a guest, no watch, or an empty queue. If it
takes a guest, check forwarding against the remaining queue length
and the previous allowance. A refused offer cannot produce a visit.

Use the same single staged correctness burst and keep misses. Join
records by identity, never by file order. A receiver can run before
the sender prints. No attempt observed does not imply a failed send.
Keep the original interval and reply checks. The diagnostic adds
writes and larger messages and cannot measure speed.

## One burst

[The first trace](receipts.json) has six offers. Of four direct
offers, one was refused and one arrived with no watch available. Two
helpers took a guest each. They saw 46 and 42 guests left in their
respective rooms and both successfully sent to the next inbox with
budget three. **Both recipients tried to pop and found no watch.**
They did not observe an empty queue. A helper can miss the entire
queue while the donor or watchdog holds the watch elsewhere. These
records cannot distinguish who held it, or how much work remained
at that point. All 576 replies passed. The successor witness still
returns 1. Keep this result alongside the earlier traces. It does
not explain an uninstrumented run or establish frequency. The
[next experiment](local_pop.md) keeps the queue visible on a quick local pop.

[Replay](receipts.py) checks every recorded send, pop and visit,
including setup and reuse. A room and sequence identify the root.
Within it, the sender identifies the hop because [the four-hop
bound](RelayRoute.lean) precludes revisiting a worker. An absent
watch returns 129 only on a failed pop in this diagnostic. This
is outside the room's capacity of 128. For a successful first pop,
check exactly the expected next offer including any refusal. Count
only complete intervals in the original window for the witness.

An accepted offer with no observed first attempt is unobserved.
A first pop with no completed visit is unfinished. These records
may be cut short at collection. Missing entire chains or trailing
visits cannot be excluded. A failed send does not distinguish full
from closed. The [controls](test_receipts.py) reorder marks and
change identity, refusal, routing, budget and attempt sequence.
Synthetic observations are only replay tests.

## Repeat

Use the [same setup](relay.md#repeat) and a fresh output directory.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
python -B -m unittest "$m.test_receipts"
python -B -m "$m.receipts" --build "$out/receipts"
taskset -c 0,1 python -B -m "$m.receipts" "$out/one.json" --capture "$out/receipts"
python -B -m "$m.receipts" "$d/receipts.json"
```
