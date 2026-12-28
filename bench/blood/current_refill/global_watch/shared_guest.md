# Can a free helper serve the next guest while the first is busy?

The [four-guest design](four_guests.md) moves four connections at
once. A helper calls the application for the first before it can
start the second. Local #303 policy for this disposable Blood store
under RFC 9112 §9.3.2. Each socket, including buffered input, belongs
to exactly one owner. A slow application on one socket should not
make unrelated ready connections in the same transfer inaccessible
to another free helper.

Keep one listener, four watches with one local worker each, four
additional helpers, 512 slots and the same body budget. Use a single
four-place channel, holding one guest per entry. With the watch still
private, after the donor takes one, try at most four sends per original
offer. At the first refusal put the guest back and stop. On receipt
serve one guest then check the channel again. No local borrowing,
per-worker inboxes or blocking send. This trades four visits per
message for more channel operations and a smaller queued footprint.

With eight ready guests the donor keeps one and offers four.
Hold the first transferred visit until another helper has completed
the remaining three or the test guard fires. Check both the old and
new helper loops on real channels. Check all identities and preserve
the negative control. Separately require the same overlap witness
and wire checks as before, comparing both orders on the same four
CPUs. Retain any missed witnesses. A witness is not a speed test.

## Which guests can a second receiver reach?

**All three with a shared queue, zero with a private packet.**
[The fixture](test_shared_guest.py) extracts the generated donor fan,
receiver and channel operations. Use eight numbered guests in room
zero. Guest eight belongs to the donor. Enqueue seven through four,
then close the channels to bound the second receiver's turn. Let the
first receiver take seven and signal entry, run the second receiver
through return, then release the first. Verify the other three have
already reached the recorder before release. The old design fails
that assertion and passes the zero-progress control. Both finish
all four visits. Latch timeouts fail the test. This forced schedule
substitutes a recorder for application service and an empty watch for
later borrowing. It establishes accessibility in the native loop.

## What happened on sockets?

All 576 replies per arm verified, including distinct bodies and reuse.
The [first order](shared-dispatch.jsonl) missed the existing witness
on **both** arms and returns 1. [Reversed](shared-dispatch-reverse.jsonl),
both reached it. The independent build by `rattle_watches` from
8038c7f0 plus the shared adapter matched the marked hash.

| Order | Dispatch | Sends accepted / tried | Direct visits | Later visits | Peak for a single publication | Concurrent rooms µs |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| First | Private | 5 / 16 | 20 | 4 | 1 | 0 |
| First | Shared | 4 / 8 | 4 | 0 | 1 | 439.634 |
| Reverse | Shared | 4 / 7 | 4 | 0 | 2 | 0 |
| Reverse | Private | 4 / 16 | 16 | 0 | 2 | 126.927 |

The shared queue accepted one guest from each room in the first run.
Different rooms overlapped for 440 µs, yet no publication could reach
two helpers. In reverse, room three supplied all four guests and
two helpers overlapped on that publication. Rooms zero and two had
their first offers refused. These are different schedules with the
same binary. Reducing a helper's private backlog did not ensure a
fair distribution of the four queue places.

Private sends move four guests each and allow later borrowing.
Shared sends move one each and stop on refusal. Even the number of
queued guests can differ by a factor of four. Marking and staging
change timing, helper intervals include descheduling, and the donor's
own visits are unobserved. [Replay](shared_marks.py) checks matching
accepted guests, refusal boundaries, seat and worker exclusivity and
overlap within the staged window. Missing entire publications, actual
queue depth and final stack restoration cannot be inferred from these
marks. No throughput or CPU claim follows.

## Admission

The unmarked [full](shared-full.jsonl) and [uneven](shared-skew.jsonl)
checks passed 12/12 and 8/8 on two CPUs with exactly the expected
departures and 512 reuses each. All 84 ordered pairs, three EOFs and
384 interleaved replies verified. Only four watches use the new code.

For 65 arrivals, last start measures client launch spread. Max open
through send, send through verification and total are separate maxima
in ms. Client scheduling can affect all three. Server CPU covers the
arrival and verification loop. Peak RSS includes startup.

| Watches | Last start | Max open and send | Max reply | Max wait | Server CPU ms | Peak KiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 4.876 | 0.949 | 329.357 | 329.455 | 18.528 | 3124 |
| 2 | 8.047 | 1.768 | 290.498 | 290.517 | 19.361 | 3260 |
| 4 | 3.930 | 0.569 | 280.677 | 280.695 | 16.523 | 3276 |

One run per cell. The earlier four-watch result of 176.907 ms still
stands. Neither establishes admission with eight protected requests
or a lead over Hyper. Keep this experiment off the shipping listener.

## Why trust the bounds?

- [Lean](SharedGuest.lean) proves at most 16 attempts, ordered prefix
  transfer and conservation on refusal given private access to the stack.
  Native tests feed the 128 vectors into the real fan with a 16-place
  test channel, the four-place channel and a closed channel. Dropping
  the guest on full or closed fails separately.
- [TLC](SharedGuest.tla) explored 18,460 states for two donors and two
  receivers, including a stalled receiver. [Controls](test_shared_guest_model.py)
  catch loss on full or closed, retry, copy, overflow, reverse dequeue
  and private retention. Assume a linearizable FIFO, private pop through
  restoration, and unique guests. No proof of the runtime, scheduling,
  fairness, shutdown cleanup or a deadline.
- [Vigil](../../../../spec/vigil/refill_news.vigil) model checked 60
  states with a fixed stalled first visit, an available second helper
  and a refused fifth offer. It catches loss on refusal and a private
  packet. Its counts alone cannot distinguish swaps. No Vigil judge
  connection is claimed.

## Repeat

Use [the previous setup](four_guests.md#repeat) with fresh outputs.

```bash
m=bench.blood.current_refill.global_watch
pin=9fe0b45e8abb654fc36c97462bdd2cfa65c00ca33c3960998a6494bb53f81e23
python -B -m "$m.four_guests" "$out/four" --marked
python -B -m "$m.shared_guest" "$out/shared" --marked
python -B -m "$m.shared_guest" "$out/store"
taskset -c 0-3 python -B -m "$m.shared_dispatch" "$out/first.jsonl" --capture "$out/four" "$out/shared"
taskset -c 0-3 python -B -m "$m.shared_dispatch" "$out/second.jsonl" --reverse --capture "$out/four" "$out/shared"
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
python -B -m unittest "$m.test_shared_guest" "$m.test_shared_guest_model" "$m.test_shared_marks"
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
```

For offline replay omit `--capture` and its arguments. Keep a nonzero
exit for missed overlap even when every reply is correct.
