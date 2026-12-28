# Did the queued reply reach the kernel before the deadline?

Keep the [armed handover](armed_tail.md) unchanged. Under local
#303 policy the ninth GET must have a verified response in strictly
less than one second. RFC 9112 §§9.3.2 and 9.6 require preserving
request order and the closing exchange. Do not end a partial
request to recover time. Do not substitute receipt for verification.

Add Linux software receive timestamps to the ninth socket only.
Use one, two and four watches, eight workers and eight total seats
on CPUs 0 and 1. Test the plain and marked versions in both orders.
Retain all failures. Look for an otherwise timely kernel timestamp
with late verification. Check whether the time after the timestamp
is larger than the interval between preparing output and receipt.
A late first suffix prevents even an instantaneous handover. A
timely first suffix does not guarantee the donor is ready.

## Result

All 3,948 replies checked. Four waiters met the deadline. **None of
the eight misses had a timely receive timestamp.** Seven were late
at the earliest final suffix. That leaves one case in which speeding
the final handover might have helped.

With four watches in the first plain run the first attempt left
314,691 ns. The reply reached the kernel at least 678,103 ns late.
Another 133–135 µs passed before verification. Even removing that
entire last interval cannot recover the miss. The plain build has
no server marks to divide the preceding time. Conversely, the
reverse plain two-watch run left only 254,034 ns after verification.
Its packet arrived with at least 905,385 ns left. Counting receipt
as success would have hidden more than 650 µs of the wait.

[First order](waiter-receipt.jsonl.gz) and [independent reverse](waiter-receipt-reverse.jsonl.gz).
Times in ms. Receipt bounds are rounded **outwards** to µs. Excess
is the time over 39 requested 30 ms pauses for the earliest final
sender. Reply is its total time from send completion to verification
on those 39 exchanges, including scheduling. CPU covers the entire
workload for each process. Peak is server VmHWM in KiB.

| Order | Watches | Marks | Excess | Reply | First attempt | Receipt | Verified | Server CPU | Client CPU | Peak |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 1 | Off | 15.479 | 11.581 | 1000.520 | 1001.680–1001.682 | 1002.082 | 22.544 | 57.076 | 2688 |
| First | 1 | On | 8.922 | 18.937 | 1001.155 | 1003.385–1003.387 | 1004.157 | 49.523 | 89.076 | 2796 |
| First | 2 | Off | 56.004 | 114.194 | 1177.852 | 1181.349–1181.351 | 1183.231 | 121.542 | 250.895 | 2848 |
| First | 2 | On | 98.052 | 52.593 | 1163.573 | 1167.805–1167.807 | 1169.637 | 131.345 | 234.655 | 2896 |
| First | 4 | Off | 14.488 | 13.714 | 999.685 | 1000.678–1000.680 | 1000.812 | 42.162 | 66.518 | 3136 |
| First | 4 | On | 7.773 | 11.774 | 989.932 | 991.352–991.353 | 992.187 | 105.231 | 163.692 | 3188 |
| Reverse | 4 | On | 10.041 | 10.209 | 992.119 | 993.384–993.387 | 993.960 | 36.147 | 54.359 | 3172 |
| Reverse | 4 | Off | 9.248 | 12.167 | 992.781 | 994.133–994.135 | 994.258 | 41.979 | 63.188 | 3132 |
| Reverse | 2 | On | 11.101 | 20.181 | 1007.739 | 1008.436–1008.438 | 1008.675 | 35.164 | 72.737 | 2924 |
| Reverse | 2 | Off | 10.409 | 12.766 | 997.777 | 999.094–999.095 | 999.746 | 35.745 | 60.666 | 2848 |
| Reverse | 1 | On | 19.741 | 15.317 | 1009.908 | 1010.645–1010.647 | 1011.269 | 44.355 | 75.645 | 2780 |
| Reverse | 1 | Off | 12.457 | 20.629 | 1009.845 | 1012.191–1012.193 | 1012.475 | 45.514 | 80.520 | 2688 |

On **all six marked handovers**, even the minimum time between
receipt and the read returning exceeded the maximum from preparing
output to receipt. This last read interval includes kernel, wakeup
and Python work. Those costs cannot be separated using these observations.
The table uses the latest possible receipt for both adjacent
intervals and reports µs. The assignment mark is the new guest's
acceptance clock. The output mark precedes the write.

| Order | Watches | Release to assignment | Assignment to output | Output to receipt ≤ | Receipt to read return ≥ | Read return to verified |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 1 | 81.230 | 6.570 | 1.632 | 733.326 | 37.715 |
| First | 2 | 287.179 | 52.888 | 1.822 | 1614.500 | 216.610 |
| First | 4 | 111.980 | 27.661 | 5.378 | 782.804 | 51.105 |
| Reverse | 4 | 42.423 | 13.249 | 1.733 | 529.540 | 44.316 |
| Reverse | 2 | 20.109 | 31.557 | 3.786 | 171.087 | 66.758 |
| Reverse | 1 | 17.226 | 41.862 | 4.556 | 483.864 | 139.115 |

## How to read the clocks

The [probe](waiter_receipt.py) selects the waiter by the thread
running the original `admitted` call. The eight owners and all
replacement sockets retain the original readers. Only the waiter
uses [recvmsg](../../../../tests/server/admission/receive_stamps/stamps.py)
with Linux SO_TIMESTAMPNS_NEW, enabled before its GET. Each waiter
had one nonempty read of 88 bytes. One read may span TCP segments.
Reject multiple nonempty reads for this diagnostic. Keep the HTTP
checks and the original end time after checking the entire reply.

Assume a constant difference between Linux realtime and monotonic
clocks across the exchange. Intersect the two offset brackets and
bound the stamp by the observed read return and, on the plain build,
the first possible suffix. On the marked build require it after the
waiter's [output preparation](service_build.py) on the port matched
by [the seat replay](turnover_seat.py). Require the [two EOFs](armed_tail.py)
and retain the acceptance and release checks. A compatible offset
cannot prove clock stability. The reading can perturb scheduling.
These samples cannot reclassify a previous run or rank builds.

[Lean](WaiterReceipt.lean) proves the bounds under those assumptions.
An interval straddling the cutoff admits both the last timely ns and
the exact deadline. Preserve that uncertainty even though verification
has definitely missed. [Tests](test_waiter_receipt.py) move verification
alone across the deadline, swap the port and change clock samples,
read counts and packet times. The existing [TLC model](TurnoverSeat.tla)
covers predecessor selection for two seats. [Vigil](../../../../spec/vigil/refill_turnover.vigil)
judges the marked handovers and the original deadline. Neither model
covers kernel timestamp accuracy. The nanosecond check runs separately.

## Repeat

Use the [armed build setup](armed_tail.md#repeat), Linux x86-64,
the exclusive timing lock and a fresh directory. Use new paths and
append `--reverse` for the second capture and replay. Both captures
and replays return 1 for the saved misses. rattle_watches rebuilt
the marked host from fceab44f, matched both pins and ran reverse.
admission_model wrote and tested the Lean classifier.

```bash
m=bench.blood.current_refill.global_watch
python -B -m "$m.armed_move" "$out/plain"
python -B -m "$m.armed_tail_build" "$out/marked"
taskset -c 0,1 python -B -m "$m.waiter_receipt" "$out/w.jsonl.gz" --capture "$out/plain" "$out/marked"
python -B -m "$m.waiter_receipt" "$out/w.jsonl.gz" --trace "$out/w.trace"
"$VIGIL" judge spec/vigil/refill_turnover.vigil "$out/w.trace" --unit ms
python -B -m unittest "$m.test_waiter_receipt" "$m.test_armed_tail" "$m.test_turnover_seat" "$m.test_turnover_seat_model" "$m.test_vacant_trial"
```
