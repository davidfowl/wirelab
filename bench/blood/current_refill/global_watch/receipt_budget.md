# When did the reply reach the client?

In the [wake study](wake_budget.md), time from output preparation
to verification covered work in both processes. For #303, keep the
one-second deadline, eight slots, eight workers, initial replies and
40 ordered follow-ups. Use Linux software receive timestamps to
split that interval on the same marked Blood binary. Keep the
ordinary Python sleeps. Each complete request has one outstanding
reply. The next request has only its initial byte on the wire,
so RFC 9112 §9.3.2 order lets the client associate a response with
its request. No connection changes before the last reply.

For each earlier exchange bound elapsed time from output preparation
to the timestamp and from there to verification. Use both clock
endpoints. Record a failure on inconsistent clocks or ambiguous
identity. Recompute the earliest final suffix separately for each
bound over all eight clients. Do not use an adjusted time to grade
the waiter. Test one, two and four watches once per order. Keep
the previously recorded marked runs without receive sampling.

## First order

All three [stamped waits](receipt-budget.jsonl.gz) passed. Among
936 preceding exchanges across the three launches, **935** spent
more time after the kernel stamp than between output preparation
and the stamp, even comparing the shortest later interval with the
longest earlier one. This comparison excludes the time before
output preparation. It cannot establish a server throughput win.

Each row covers one launch. The last two columns sum bounds over
312 earlier exchanges (eight clients times 39). Those exchanges
overlap. Never add the sums to a wait or to process CPU. Times in
ms, peak server RSS in KiB.

| Watches | Wait | Server CPU | Client CPU | Peak KiB | Output to receipt | Receipt to verified |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 993.491 | 54.405 | 72.309 | 2764 | 1.382–1.698 | 87.287–87.602 |
| 2 | 995.044 | 60.165 | 62.532 | 2876 | 1.364–1.561 | 82.219–82.415 |
| 4 | 998.367 | 81.061 | 69.608 | 3168 | 1.273–1.423 | 80.371–80.521 |

## Independent reverse order

The [reverse order](receipt-budget-reverse.jsonl.gz) on a fresh
9fa87a2d build with the same binary digest again found **935 of 936**
exchanges with a longer interval after receipt. Across the two orders
that is 1,870 of 1,872. It says nothing about the cost *before*
Blood prepared the response. The four-watch reverse launch missed
the original deadline. Preserve that miss alongside the five
successful launches. The number of watches alone does not explain
the variation in CPU, client head starts or elapsed time.

| Watches | Wait | Server CPU | Client CPU | Peak KiB | Output to receipt | Receipt to verified |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | 1092.388 | 191.487 | 170.251 | 3152 | 2.731–3.066 | 360.847–361.182 |
| 2 | 993.114 | 52.133 | 58.045 | 2912 | 1.136–1.264 | 69.281–69.409 |
| 1 | 972.520 | 111.635 | 164.878 | 2740 | 1.352–1.536 | 70.001–70.185 |

With four watches, the first final attempt came at 1087.215 ms.
Deleting the earlier receipt-to-verification intervals on each
client's path and taking the earliest of eight would still give
1035.876–1035.918 ms. Deleting only output-to-receipt time gives
1086.620–1086.662 ms. These are fixed-schedule bounds. Neither
is a predicted wait. Even the larger cost cannot account for this
miss by itself. Keep the driver and server costs separate when
considering a change to the request path.

## Measurement limits

The [original Linux controls](../../../../tests/server/admission/receive_stamps/control.py)
[distinguished](receipt-controls.json) a held read from a held
response and a held last body byte. Each held interval exceeded
150 ms. The [stamped reader](../../../../tests/server/admission/receive_stamps/stamps.py)
uses the final nonempty recvmsg for a checked reply. A timestamp
can describe more than one segment. It is a software observation,
not the time the application consumed the last byte. Realtime minus
monotonic time must remain constant over the measurement. Two
consistent clock samples cannot prove that assumption. Replay
requires that a single offset also explain every response in a
launch. It intersects the clock samples with all 329 intervals from
stamp minus verification through stamp minus pre-output time.
Two records forced to opposite offset endpoints each pass alone
and fail together. The published bounds retain the full original
clock uncertainty for each reply.

[Replay](receipt_budget.py) requires the existing nine lifetimes,
tracked socket identities, worker sequence checks and 329 replies
per launch. Empty replacement sockets after announced closes must
carry no responses. It intersects the timestamp interval with the
time from the worker's pre-output clock to verification. The
send call may still be running after receipt. Each side can vary
within the clock bounds. [Lean](ReceiptBudget.lean) proves the
two complementary intervals sum to the measured duration for
any receipt within those bounds and checks both endpoints on
each reply. [Tests](test_receipt_budget.py) reject a shifted
packet, inconsistent offsets and a missing visit. No guarantee
is made for unrelated clocks or multiple outstanding responses.

## Related checks

The [public .NET experiment](../../../../tests/server/admission/receive_stamps/README.md)
uses the same reader at 128 slots. It recorded client pauses without
these Blood worker clocks. [Native Rattle](../../../../tests/server/admission/rattle_timing.py)
can hold a read after establishing that a reply arrived, and checks
the ordering against its own slot events. Neither provides a matched
timing or throughput comparison with these eight-slot Blood runs.

## Repeat

Use the [marked binary and environment](wake_budget.md#repeat)
under the same exclusive lock. Use fresh filenames. Reverse both
capture and replay with `--reverse` for the independent order.

```bash
taskset -c 0,1 python -B -m tests.server.admission.receive_stamps.control --keep "$out/controls.json"
taskset -c 0,1 python -B -m "$m.receipt_budget" "$out/stamps.jsonl.gz" --capture "$out/marked"
python -B -m "$m.receipt_budget" "$d/receipt-budget.jsonl.gz"
python -B -m "$m.receipt_budget" "$d/receipt-budget-reverse.jsonl.gz" --reverse
python -B -m unittest "$m.test_receipt_budget" tests.server.admission.receive_stamps.test_stamps tests.server.admission.receive_stamps.test_report
```
