# Can one helper take four ready guests in one handoff?

[One connection per message](dispatch_width.md) let one helper run
through a publication before another started. Try four complete guests
per message. The donor keeps its own connection and offers at most one
packet per eight ready, capped at four packets. Keep four donors,
four helpers, four single-entry inboxes, one listener, 512 slots and
the existing shared budget.

Local policy under RFC 9112 §9.3.2. Keep every connection with
its own buffered input and only one owner. Pop four in stack order
before publishing the watch. If too few remain or a send fails,
restore the popped guests in reverse push order. A helper serves the
four in order before trying up to four more pops, preserving the
eight-visit limit. The inbox drain owns all four if never delivered.
A slow helper could delay three extra connections. Do not apply this
experiment to the public listener or change shutdown policy.

Require the [existing witness](fan_marks.py) of two complete overlapping
helper visits on the same publication, plus exact seat and order for
all four transfers. Compare to one guest per offer in both orders
using the same staged burst of 192 GETs and a reuse check on each
connection. Keep every miss. Check unmarked admission and ordered
replies separately. This tests reachability, not throughput.

## What actually overlapped?

Both designs reached the witness in each order. Earlier attempts
with a single guest [missed it twice](dispatch_width.md), and the
new [regression](test_four_dispatch.py) keeps those failures. Four
guests put more visits on helpers in both runs. Peak overlap went up
in one order and down in the other.

| Order | Guests per offer | Accepted / offered | Direct visits | Later pops served | Peak on one publication | Across rooms µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Forward](four-dispatch.jsonl) | 1 | 5 / 12 | 5 | 0 | 2 | 2.899 |
| Forward | 4 | 9 / 16 | 36 | 24 | 4 | 122.691 |
| [Independent reverse](four-dispatch-reverse.jsonl) | 4 | 9 / 16 | 36 | 8 | 2 | 749.073 |
| Reverse | 1 | 4 / 16 | 4 | 0 | 3 | 0 |

Every arm verified setup, staged GET and reuse on all 192 connections
on four shared CPUs. `rattle_watches` reproduced the marked executable
from a separate export of 21e37a24 plus [the generator](four_guests.py)
and ran the reverse order. The [checker](four_marks.py) joins each
accepted offer to four direct visits by room, publication, offset,
worker and seat. A refusal followed by another offer must supply the
same four seats. It reuses the existing worker, seat and interval
checks. Across rooms counts wall time with complete helper visits
in two or more rooms. Only the peak column requires a common
publication. Intervals can include descheduling. No donor or CPU
execution intervals were collected. A seat does not identify an
HTTP request. A completely missing publication or a wrong final
restoration can escape replay.

## Does the unmarked listener still admit and reuse?

The [full checks](four-full.jsonl) passed 12/12 with 0, 1, 8 and 65
waiters. Each retired exactly the expected oldest set and verified
512 reuses. [Uneven occupancy](four-skew.jsonl) passed 8/8, preserving
a returning oldest owner and using any vacancy first. All 84 ordered
pairs, three EOF cases and 384 interleaved replies checked. Only the
four-watch arm uses this dispatch path. The smaller arms retain the
existing grouped implementation.

For 65 arrivals, the last start is relative to the start of the
client loop. Max open through send, send through verified reply and
whole wait are separate maxima in ms. Server CPU covers all 65
arrivals through verification. Peak RSS includes startup.
One observation each on two shared CPUs. Scheduling, connect
and socket work remain mixed within those intervals.

| Watches | Last start | Max open and send | Max reply | Max whole wait | Server CPU ms | Peak KiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 17.789 | 12.065 | 274.035 | 274.056 | 28.247 | 3132 |
| 2 | 3.144 | 0.227 | 300.454 | 300.474 | 12.313 | 3192 |
| 4 | 4.714 | 0.689 | 176.888 | 176.907 | 11.627 | 3464 |

Keep this on the research branch. Idle retirement does not settle
the [split request deadline](header_memo.md). No speed comparison
against Hyper, concentrated throughput result or release claim.

## What guards the transfer?

- [Lean](FourGuests.lean) proves capacity for each offer assuming
  private access and the original ready count, exact stack restoration,
  separation for distinct guests and the visit limit. [Native tests](test_four_guests.py)
  use the emitted fan, stack and channel operations with numbered
  linear guests. Check all 128 ready counts, all 16 acceptance masks
  with full and closed inboxes, and forced shortage at depths 0–3.
  Swapping two pushes after a partial pop or a rejected packet fails.
- [TLC](FourGuests.tla) checked 653 distinct states for two donors
  with 16 ready each, one contested receiver and short inputs.
  [Seven controls](test_four_guests_model.py) cover restoration,
  duplication, ordering, early borrowing and a ninth visit. Private
  pop through send or restoration is atomic to the other actors.
  Borrow and service are combined. No fairness or cleanup proof.
- [Vigil](../../../../spec/vigil/refill_news.vigil) model checked
  120 states for two offers and a receiver. Borrowing before the
  fourth visit or retaining the old seven extra attempts fails.
  Counts alone miss identity swaps. No Vigil judge connection.
  A helper that stalls mid-packet still delays later guests. Neither
  cancellation during a visit nor teardown is qualified by this test.

## Repeat

Use the [same build setup](direct_guest.md#repeat), with fresh paths
and TLC_JAR. No throughput driver is required.

```bash
m=bench.blood.current_refill.global_watch
pin=5e3fc9e4ace3021da1aeaaec827e616ff1b923cffc2deb2943e4a965a77a78ae
python -B -m "$m.direct_guest" "$out/one" --marked
python -B -m "$m.four_guests" "$out/four" --marked
python -B -m "$m.four_guests" "$out/store"
taskset -c 0-3 python -B -m "$m.four_dispatch" "$out/first.jsonl" --capture "$out/one" "$out/four"
taskset -c 0-3 python -B -m "$m.four_dispatch" "$out/second.jsonl" --reverse --capture "$out/one" "$out/four"
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
python -B -m unittest "$m.test_four_guests" "$m.test_four_guests_model" "$m.test_four_marks" "$m.test_four_dispatch"
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
```

Omit `--capture` and its binary arguments for offline replay.
The staged witness returns 1 if either build misses overlap.
