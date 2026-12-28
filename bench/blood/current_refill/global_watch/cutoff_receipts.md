# Did replies arrive before the last opportunity?

For #303 run one split admission check per watch count in each
order on the same native [reply build](reply_spare.md), recording
Linux receive timestamps only at the clients. Keep the eight seats,
eight workers, 328 checked incumbent replies, strict one-second
deadline and prior misses. Each owner must finish its current GET
before attempting the next suffix. The only other request byte
in flight is the next G (RFC 9112 §9.3.2).

At the [first missed round](cutoff.md), count how many clients
had yet to attempt that round, how many had a receipt certainly
before the cutoff, how many certainly had none yet and how many
have an ambiguous timestamp. For those already received, separate
verified from unverified. Keep the client and server CPU clocks
and server peak RSS separate. No throughput comparison.

Also bound the earliest final attempt if each of the first 39
follow-ups cost zero time from send attempt to kernel receipt.
Hold head starts and all other durations fixed per client. Even
this removes some client time. If the result still misses, tuning
the server alone within those intervals cannot recover the wait
under those assumptions. If it fits, that does not show the
schedule is achievable.

## What the unchanged server did

The [forward order](cutoff-receipts.jsonl.gz) passed by as little
as 1.232 ms. All three [reverse waits](cutoff-receipts-reverse.jsonl.gz)
missed. The waiting client's kernel received all three replies
after the deadline. Delayed verification of that reply alone
cannot explain any of those misses. Keep the [seven prior
failures](cutoff.md) as well. These are different schedules.

Times in ms. Final is the first attempt by any incumbent to send
the last suffix. Floor is the range for that earliest attempt
after removing all 39 intervals on each path. The identity of
the earliest client can change. RSS is peak server KiB.

| Order | Watches | Verified waiter | Final | Floor | Server CPU | Client CPU | RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 1 | 996.725 | 995.865 | 988.317–988.368 | 46.224 | 71.042 | 2680 |
| Forward | 2 | 996.328 | 995.073 | 986.866–986.881 | 61.715 | 76.816 | 2824 |
| Forward | 4 | 998.768 | 997.545 | 990.272–990.300 | 80.634 | 72.279 | 3136 |
| Reverse | 4 | 1048.155 | 1020.871 | 997.201–997.252 | 271.822 | 92.778 | 3136 |
| Reverse | 2 | 1005.574 | 1004.151 | 992.428–992.458 | 76.395 | 92.338 | 2840 |
| Reverse | 1 | 1001.703 | 999.773 | 990.559–990.590 | 56.826 | 69.968 | 2696 |

With four watches in reverse, at the 340 ms cutoff for round 18,
seven clients had yet to attempt that round. Client 7 had started
5.269 µs earlier, was still sending and received its reply at least
155.699 µs later. With two watches at round 35 (850 ms), client 3
had attempted 99.304 µs earlier and finished sending. Its receipt
was at least 87.177 µs late. Again seven had yet to attempt that
round. In both cases the exchange still had work in flight. No
worker marks distinguish client send delay, server scheduling,
handler time or transport.

With one watch two final attempts beat the deadline. Even the
closing client's attempt left only 227.424 µs. Its reply reached
the kernel at least 264.963 µs past the deadline and the waiter's
at least 1.222807 ms late. The clocks cannot establish which
slot the waiter received.

## Is shaving time from request processing enough?

On the four-watch miss even saving **88.2%** of the entire observed
attempt-to-receipt time on every path leaves all final attempts late.
The corresponding two-watch bound is **36.8%**. These include client
and kernel time. Assume zero time to serve the waiter, use the upper
endpoint of each removable interval and hold all other durations
fixed. [Lean](Savings.lean) checks the inequality on all eight paths.
Increasing either bound by 0.1 percentage point invalidates the
exclusion on at least one path. Neither number predicts a speedup.
An earlier change to scheduling can move other intervals as well.
Look at the cost of keeping multiple watches awake while all seats
are busy. The four-watch CPU difference warrants investigation but
cannot identify its cause from one run per order.
See [the follow-up with eight held prefixes](armed_idle.md).

[Replay](cutoff_receipts.py) intersects the two clock samples and
all 329 exchanges to constrain a single realtime offset. This assumes
a stable offset and uses Linux software timestamps from the final
nonempty receive. The observer can change scheduling. No server code
changed. The independent reviewer admission_model used a separate
source export with the same pinned binary, captured the reverse order
and independently reproduced the bounds. [Controls](test_cutoff_receipts.py)
check ambiguous timestamps, a missing stamp, incompatible offsets,
the previous marked miss and the original failed verdicts.

## Repeat

Use the [same native example](reply_spare.md#repeat) and timing lock.
Capture to new paths only, appending `--reverse` for the other order.
The archived forward replay exits 0 and reverse exits 1.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
taskset -c 0,1 python -B -m "$m.cutoff_receipts" "$out/new.jsonl.gz" --capture "$out/example"
python -B -m unittest "$m.test_cutoff_receipts"
python -B -m "$m.cutoff_receipts" "$d/cutoff-receipts.jsonl.gz"
python -B -m "$m.cutoff_receipts" "$d/cutoff-receipts-reverse.jsonl.gz" --reverse
```
