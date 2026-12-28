# Can the local worker leave a ready queue visible?

[The routed trace](receipts.md) shows two accepted hints reach a
helper when no watch is in the room. Test one narrower policy. When
the local worker would take the watch, its cost estimate is at most
50,000 ns, there is no outstanding initial offer count on the watch
and a guest is ready, pop one guest under the existing aside lock.
Leave the watch available with the same stamp refresh and watchdog
wake as a normal quick visit. No application code, poll, send or
wake may run under that lock. The local worker still owns exactly
one guest. In every other case retain the prior handoff including
ordinary watch acquisition, polling, first offer and slow path.

Keep RFC 9112 §9.3.2 per-connection order, eligibility and aggregate
limits. Check the old queue-missing schedule with a local worker and
a helper, then check the actual executable with the same admission,
reuse, ordering and single-burst fixtures. A watchdog can still hold
the watch and a queue can drain before help arrives. No assumption
about improved throughput or fairness.

## Result

[Full admission](local-full.jsonl) passed 12/12 and [uneven
admission](local-skew.jsonl) passed 8/8. Every case verified reuse
of 512 connections. The same binary passed 84 ordered pairs, three
EOF checks and 384 interleaved responses. Only the four-watch path
uses the [new code](local_pop.py). One and two watches are controls.

With 65 newcomers, times are in ms. Latency columns are independent
maxima. PSS was unchanged between the two samples in each row.

| Watches | Connect through send | Send to checked reply | Whole exchange | Server CPU | PSS KiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1.301 | 323.869 | 323.894 | 14.408 | 2510 |
| 2 | 11.361 | 265.849 | 266.128 | 44.220 | 2650 |
| 4 | 0.605 | 265.923 | 265.944 | 15.290 | 2618 |

The [driver](../../../../tests/server/admission/handover/window/watch/batch/run.py)
sends every request before reading any reply. Client scheduling and
checking time can affect measured latency. CPU covers the entire
arrival and reply phase. There is no intended wake time here. These
single admission checks cannot qualify active speed or split timing.

**No helper service appeared in [the marked burst](local-marks.json).**
All three direct offers were received with the watch away. All 576
replies passed. The [same witness](local_marks.py) returns 1. It
does not record which worker took the watch or whether the fast path
ran on these sockets. The experiment removes one opportunity for a
miss. Another exists even after a successful quick pop.

## Why the miss remains possible

The watchdog can read an old stamp, then take the watch after a
local pop has put it back with a fresh stamp. In the pinned
`guard_open`, only `offer_watch` compares timestamps. The alternative
`take_up` obtains the watch unconditionally under the lock. The
helper can then miss a ready guest. This is a [TLC witness](LocalPop.tla)
and a reason to preserve the watchdog case when assessing changes.
It cannot establish what happened in the marked run. The
[conditional take](guard_stamp.md) checks this schedule separately.

[TLC checks](test_local_pop_model.py) cover 654 distinct states,
0–2 guests and one turn per actor. They show that a helper and
local worker can hold different guests, and catch eight mistakes.
Model a distinct nonzero refresh. Omit the simultaneous offer CAS,
wake delivery, polling, shutdown and repeated turns. The
[Vigil scenarios](../../../../vigil/models/refill_news.vigil) isolate
the no-watchdog case. Both making a partial pop visible and copying a
guest fail. No build marks judged against those scenarios.

[Lean](LocalPop.lean) proves the eligibility and exact remaining
stack on success, assuming a distinct list ordered next-pop first
for the two-worker result. The [native fixture](test_local_pop.py)
compares 48 inputs. It substitutes tagged guests and an empty wake
handle. The original `take_up` hides the next guest from a helper.
The new local operation leaves it visible before service. The test
uses the compiled mutex, real clock, actual helper pop and stamp.
Changing the equality boundary, accepting a pending offer, clearing
the refreshed stamp or skipping the wake flag exchange fails.
An independent rebuild by admission_model matched the unmarked
binary. The reviewer confirmed the Lean and lock tests, replayed
the same 20 admission passes and reproduced the recorded witness
miss offline. The review exposed two gaps. A separate native test
now checks actual wake delivery to a poller and fails when the
wake call is removed. A source check covers both generated donor
loops and catches bypassing the new operation or skipping service.
The fixture serializes the workers at the unlock boundary. No claim
about fairness, elapsed time or throughput.

## Repeat

Use [the same setup](relay.md#repeat) with a fresh directory.
The final recorded miss exits 1 by design. Run each check separately.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
pin=e8d8b0a6824b9999c0e2e489873c5a0b4914fdda208773c2c9a7c58baf4d41ec
python -B -m "$m.local_pop" "$out/local-pop"
python -B -m "$m.local_pop" "$out/local-marks" --marked
python -B -m unittest "$m.test_local_pop" "$m.test_local_pop_model" "$m.test_receipts" "$m.test_relay_route"
vigil/bin/vigil check vigil/models/refill_news.vigil
vigil/bin/vigil mutants vigil/models/refill_news.vigil
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/local-pop"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/local-pop" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.local_marks" "$out/one.json" --capture "$out/local-marks"
python -B -m "$m.local_marks" "$d/local-marks.json"
```
