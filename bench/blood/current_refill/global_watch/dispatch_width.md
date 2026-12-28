# Do the same transfers overlap on four CPUs?

[Two CPUs](direct_guest.md) shared by the server and driver allowed
complete visits but no overlap. Earlier [worker diagnostics](README.md#can-one-room-use-workers-from-the-whole-listener)
shared four CPUs and observed overlap on another workload. Check whether
the same staged burst can reach two simultaneous visit intervals when
both processes inherit that wider mask. CPU eligibility does not guarantee
execution. Keep the two-CPU checks and every missed witness.

Run [room hints](fanout.md) then [linear transfers](direct_guest.md)
once each, one staged GET per connection on 192 peers plus exact setup
and reuse checks. For independent reproduction reverse the order.
Use the same marked binaries, four watches, eight request workers,
512 total seats and original replay checks. Require two complete
overlapping helper visits from one publication inside the staged
interval. Keep exit 1 for any missed witness. Sample every visible
thread's allowed CPUs when the child is stopped and after reuse.
This is a scheduling diagnostic only.

## An independent question about runtime threads

Can the actual fan, receiver loop and first visit be active on four
different runtime threads for one publication? Use a native fixture
with four real one-place channels and a single 32-guest batch. Hold
each first visit at a latch until all four have arrived. Require four
distinct thread IDs, the expected seats on the right room, and no
timeout. Withhold the fourth transfer as a control. A latch forces
overlap and cannot satisfy the real HTTP witness.

## Results

**All four real bursts missed the same-publication overlap check.**
All four checked 576 replies. The masks matched at both observations.
An accepted hint may find the watch away. A transfer brings a ready
guest, but the helper may find no more work when it finishes.

| Order | Design | Accepted / offered | Successful first visits | Additional visits | Peak per publication | Distinct rooms overlapping (µs) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [Forward](dispatch-width.jsonl) | Hint | 7 / 16 | 3 | 9 | 1 | 0 |
| Forward | Transfer | 4 / 8 | 4 | 0 | 1 | 0 |
| [Independent reverse](dispatch-width-review.jsonl) | Transfer | 7 / 16 | 7 | 19 | 1 | 93.698 |
| Independent reverse | Hint | 5 / 16 | 1 | 3 | 1 | 0 |

At 72525753 admission_model used a fresh driver archive and the
previous independent builds. Both binary hashes matched. In the
reverse transfer run, worker two served seat three in room zero,
then seven borrowed guests there. By the time worker zero started
its first visit for that publication, worker two had finished all
eight. Worker zero's visit overlapped worker two serving room one.

[Replay](dispatch_width.py) adds up wall time with complete helper
intervals in at least two rooms, counting each instant once. It
does not count local workers. Concurrent intervals can include
preemption. The result does not say which cores ran the tasks.
Mask samples cannot establish each thread's placement throughout
the trial. The same fixed binary can have very different numbers
of offers. These counts cannot rank throughput or attribute changes
to the mask alone.

In the [native rendezvous](test_dispatch_threads.py), four distinct
Blood thread IDs reached the first visit on seats 31, 30, 29 and 28
before any returned. The test extracts the generated fan, restoration,
receiver and first-visit loop. It substitutes numbered linear guests,
a probe for the application and an empty follow-up pop. The one-second
latch timeout is a test guard. Removing the fourth offer and collapsing
all four thread IDs to one each failed their respective assertions.
No wait was added to either server. The runtime can run the helpers
concurrently under this controlled schedule. There is no guarantee
that a short request will give another helper time to start.

## Repeat

Follow the [hint](fanout.md#repeat) and [transfer](direct_guest.md#repeat)
build instructions for marked stores. Run under the exclusive timing
lock with fresh destinations. Keep both status codes, including exit 1
when either design misses. For the independent capture add `--reverse`
and keep the same binary argument order.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
taskset -c 0-3 python -B -m unittest "$m.test_dispatch_threads" "$m.test_dispatch_width"
taskset -c 0-3 python -B -m "$m.dispatch_width" "$out/width.jsonl" --capture "$out/fan-marks" "$out/marked"
python -B -m "$m.dispatch_width" "$d/dispatch-width.jsonl"
python -B -m "$m.dispatch_width" "$d/dispatch-width-review.jsonl" --reverse
```
