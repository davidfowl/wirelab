# Where do the 39 earlier exchanges spend their time?

Local #303 and RFC 9112 §§9.3.2 and 9.6. Keep all eight owners
and their incomplete requests until a valid boundary. Preserve
every reply and the strict one second through verification of the
ninth GET. Start with the [fixed host](current_main.md). Compare
that exact binary with a build adding only the [service clocks](service.md).
Run the same split workload once per build and watch count in
both orders, with eight total workers and slots on CPUs 0 and 1.

Use the Linux software transmission timestamp of each client
write's last byte and the software receive timestamp of its
response. Require exactly one send ID and one data read per
exchange. Earlier writes end in the next request's G. That is a
write boundary, not proof of when a server read this request.
Check the worker call and output timestamps against that interval
where available. Associate using serialized initial requests,
connection lifetimes, sequence numbers and client ports.

If remaining server work on the earlier requests explains the
misses, eliminating every observed transmit-to-receipt interval
should put at least one final attempt before one second. Compute
the minimum again across all eight after each subtraction. Hold
all other durations fixed and never change the actual verdict.
Compare this interval to the two client-side intervals together
and separately to sleep overrun. Include the original unprobed
results and preserve every failure. No sustained load.

## A faster worker cannot recover all of this wait

**All 12 waiters missed.** All 3,948 exchanges verified. In 11 runs
none of the eight owners attempted its last suffix in time. Even
removing all earlier kernel round trips independently on each client
leaves six runs with no timely attempt. The fixed server without
the packet probes previously passed [3 of 24](current_main.md).
The new probes have a cost. Neither sample grades the other.

Of the 3,744 earlier exchanges, 2,868 spent more time outside
the packet round trip than inside. Outside includes time from
the attempt to transmission and from kernel receipt through client
verification, including collecting the stamps. It excludes the
requested sleeps and their overruns. Inside includes both TCP
paths, server scheduling, the handler and sending. Only the process
clocks measure CPU consumption.

On the six marked runs, the lower bound from transmission to
Blood's dispatch mark exceeded dispatch-to-worker-entry time
**1,568 times in 1,872**. Of five marked runs with a late first
attempt, cutting the entire dispatch-to-entry delay would save none.
Neither would eliminating worker entry through output preparation
alone. Removing transmission through dispatch would move three
below one second, even using the smaller savings allowed by the
clock brackets. That interval includes the kernel, the time before
the watch next runs and processing earlier events. This points to
measuring poll return and the order in which the watch processes
ready sockets before tuning the parser.

[Forward](kernel-round.jsonl.gz) and [independently built reverse](kernel-round-reverse.jsonl.gz)
orders. Times in ms. Plain and marked both use the same timestamping
client. Round trip, outside and excess sleep are the first final
sender's sums over 39 earlier exchanges. Zero RTT takes a fresh
minimum over all eight paths, then still owes the last exchange,
handover and waiter. It is an optimistic bound under fixed other
durations. CPU covers the whole client workload. Peak server RSS
in KiB.

| Order | Watches | Server | Verified | First attempt | Round trip | Outside | Excess sleep | Zero RTT | Server CPU | Client CPU | Peak |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 1 | Plain | 1012.523 | 1010.601 | 9.781 | 14.909 | 16.677 | 1000.821 | 39.999 | 110.707 | 2688 |
| First | 1 | Marked | 1005.834 | 1003.500 | 10.703 | 15.930 | 8.405 | 992.798 | 40.659 | 90.073 | 2768 |
| First | 2 | Plain | 1004.565 | 1001.471 | 4.664 | 9.537 | 17.632 | 995.280 | 38.477 | 87.195 | 2828 |
| First | 2 | Marked | 1004.604 | 1002.310 | 4.775 | 11.467 | 17.524 | 995.901 | 35.981 | 86.620 | 2896 |
| First | 4 | Plain | 1006.910 | 1004.424 | 8.287 | 15.790 | 11.006 | 996.137 | 47.131 | 100.580 | 3116 |
| First | 4 | Marked | 1004.609 | 1003.552 | 8.226 | 14.818 | 9.713 | 995.326 | 58.572 | 112.496 | 3188 |
| Reverse | 4 | Marked | 1186.568 | 1181.088 | 20.022 | 108.056 | 84.832 | 1149.414 | 182.104 | 340.855 | 3224 |
| Reverse | 4 | Plain | 1021.521 | 1019.176 | 9.753 | 21.709 | 19.395 | 1009.422 | 80.482 | 146.588 | 3136 |
| Reverse | 2 | Marked | 1001.544 | 998.260 | 18.927 | 320.095 | 49.276 | 979.259 | 350.888 | 964.959 | 2924 |
| Reverse | 2 | Plain | 1500.998 | 1496.118 | 86.494 | 302.820 | 135.253 | 1409.624 | 240.741 | 622.876 | 2844 |
| Reverse | 1 | Marked | 1519.603 | 1511.592 | 101.225 | 321.844 | 116.822 | 1387.878 | 292.751 | 613.623 | 2824 |
| Reverse | 1 | Plain | 1021.548 | 1019.345 | 9.768 | 24.689 | 18.809 | 1009.416 | 86.623 | 175.656 | 2716 |

The reverse two-watch marked launch is unusual. First follow-ups
led the waiter by 203–578 ms across owners. The earliest finisher
had a 577.890 ms lead and left 1.740 ms. The waiter needed another
3.284 ms. The reverse one-watch marked launch spent 65.997 ms
between dispatch and entry on its earliest path, versus 2.428 ms
in the first order. Retain both. The clocks cannot explain why the
schedules differed or rank the watch counts.

## How to check

[Capture and replay](kernel_round.py) use the existing Linux x86-64
[transmission probe](../../../../tests/server/admission/transmit_time/tx.py)
with RX software timestamps on the same socket. Draining the error
queue adds client work. Require all cumulative TCP byte IDs through
the last write, one response read per send, no replacement traffic
and one compatible realtime-minus-monotonic offset for the entire
launch. Require dispatch through output preparation inside each
matched follow-up round on the [marked build](kernel_build.py).
An end-of-write ID is not a timestamp for an individual byte inside
that write. Reordering those marks would invalidate the join.

[Lean](KernelRound.lean) checks all 329 intervals per launch.
The shared offset cancels from the total outside time. The two
separate lower bounds on either side of the round trip each have
uncertainty 39 times the offset range on one path. Do not add their
upper bounds. Compatible offsets cannot rule out an intervening
clock step. [Tests](test_kernel_round.py) challenge byte identity,
clock consistency, marks, receipts and the original deadline.
Vigil judges the actual first suffix and verification offsets.
The unchanged [TLC model](ArmedMove.tla) covers owner and wake
transitions, with no claim about kernel scheduling. admission_model
checked the arithmetic. blood_hot checked the emitted worker marks
and retention of the startup and pending debit code. rattle_watches
matched both binary pins and independently recalculated all six
reverse minima.

Use the [current setup](current_main.md#repeat) with the same
timing lock. Rebuild and run again with --reverse and a new output
path. Replays of the saved files exit 1 for the missed deadlines.
Each result gives elapsed ns except for counts and named CPU and
RSS fields. The pre-transmission, post-receipt, transmission-to-call
and output-to-receipt fields give lower bounds. Add uncertainty to
each separately for its upper bound.

```bash
m=bench.blood.current_refill.global_watch
python -B -m "$m.current_main" "$out/example" --fixed
python -B -m "$m.kernel_build" "$out/marked"
taskset -c 0,1 python -B -m "$m.kernel_round" "$out/first.jsonl.gz" --capture "$out/example" "$out/marked"
g=bench/blood/current_refill/global_watch
python -B -m "$m.kernel_round" "$g/kernel-round.jsonl.gz"
python -B -m "$m.kernel_round" "$g/kernel-round-reverse.jsonl.gz" --reverse
python -B -m unittest "$m.test_kernel_round" "$m.test_service" "$m.test_armed_move_model" tests.server.admission.transmit_time.test_tx
```
