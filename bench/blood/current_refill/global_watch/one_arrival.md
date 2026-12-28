# Can one waiting GET cause two announced closes?

[The executor comparison](client_process.md) recorded three waits with
two closing replies. In two, another handshake already completed before
the second sender attempted its final suffix. To test a **single**
arrival, isolate the point where the [original split driver](../../../../tests/library/idle_slots.py)
connects again after consuming an announced close and EOF.

Local policy for #303. With eight full seats and one arrival, only
one incumbent should announce close, only on its final complete reply
(RFC 9112 §9.6). Require 328 original replies in §9.3.2 order. Require
the waiter's verified GET strictly before one second. Require every
other incumbent to stay through waiter verification. Record each
replacement attempt after all 328 replies **and** waiter verification.
Neither a second close nor a missed deadline is a passing launch.

Keep the ordinary client threads, 40 suffixes, trailing sleeps, eight
workers and the [same example](guard_park.md) at one, two and four
watches in both directions. This is a separate control. Preserve the
original prompt reconnect workload and all of its verdicts.

## Result

All six launches had one closing reply, verified all 328 incumbent
responses and met the waiter deadline. [First](one-arrival.jsonl.gz)
and [independent reverse](one-arrival-reverse.jsonl.gz) used the
same pinned example, the latter built independently. Both replays
exit 0. All times below are ms. Peak server RSS is in KiB.

| Order | Watches | Waiter | Earliest last attempt | Remaining | Server CPU | Client CPU | Peak |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 1 | 986.935 | 986.577 | 0.357 | 29.445 | 78.360 | 2680 |
| First | 2 | 987.090 | 986.315 | 0.776 | 41.363 | 43.696 | 2820 |
| First | 4 | 983.027 | 982.563 | 0.463 | 52.045 | 44.474 | 3100 |
| Reverse | 4 | 995.905 | 994.711 | 1.194 | 62.411 | 53.155 | 3076 |
| Reverse | 2 | 987.588 | 986.927 | 0.660 | 40.866 | 42.761 | 2776 |
| Reverse | 1 | 988.436 | 987.632 | 0.804 | 33.539 | 46.642 | 2692 |

[The control](one_arrival.py) uses the same client loop and verifier.
It delays construction of replacement clients only, checking once per
millisecond after EOF for the original replies to finish. It records
the start of each replacement connect and matches the resulting port
to the original client's close. The [test](test_one_arrival.py)
rejects a replacement one nanosecond before the last verification.
The other seven clients had not ended their trailing sleep before
the waiter finished. That does not prove server-side retention,
absence of silent EOF or another successful reuse. Delaying replacement
also changes scheduling. Keep the ordinary misses.

Use the [same setup](guard_park.md#repeat) with a fresh destination.
For the other order append `--reverse` to capture and replay.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
python -B -m unittest "$m.test_one_arrival"
taskset -c 0,1 python -B -m "$m.one_arrival" "$out/one.jsonl.gz" --capture "$out/example"
python -B -m "$m.one_arrival" "$d/one-arrival.jsonl.gz"
python -B -m "$m.one_arrival" "$d/one-arrival-reverse.jsonl.gz" --reverse
```
