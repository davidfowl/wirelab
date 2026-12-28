# Can Blood refill a newly vacant seat before polling again?

Local #303 rule. After the watch has observed a full room, it may
try one ordinary nonblocking accept on seeing space at its next
clock check, before putting the listener back in the poll set.
Do this only on an open listener outside retry delay. Preserve
load balancing, the reservation check inside `accept_some`, slot
and worker counts, fallback registration and the new header
deadline. The idle pressure election and its final read stay
unchanged. Protect unfinished requests and preserve response
order and announced closure (RFC 9112 §§9.3.2 and 9.6).

In the [earlier seat traces](turnover_seat.md), acceptance followed
release by tens to hundreds of microseconds. Expect to avoid a
registration and a poll when an arrival is already queued and the
last vacancy fills. Check which accept actually ran. Carry the
same release and client clocks through both orders. Measure time
to the first possible final send, release of the seat that was
actually reused, acceptance and verification separately. A faster
refill cannot rescue a wait already late before any final suffix.
Keep all misses, the strict one-second threshold from connect and
all eight incumbents' checked replies. This is a bounded admission
experiment on a disposable copy of e19c5f8a.

## Decision

**Keep this off the shipping path.** The watch can take the
waiting socket before registering the listener again. In five
handovers with a recorded peer EOF, acceptance followed release
by 13–218 µs. The earlier build took 16–241 µs on six different
handovers. These small, varying samples cannot rank the builds.
There was no remaining time budget at release in four of the five.

[Forward](vacant.jsonl.gz) passed two of six deadlines. Reviewer
rattle_watches rebuilt from 5f3d6ddc plus [the generator](vacant_probe.py),
matched both [binary pins](vacant_trial.py) and retained all six
misses in [reverse](vacant-reverse.jsonl.gz). All six marked
waiters took the new path. One failed the stricter EOF check.
Times below use milliseconds from the waiter's connect start,
except the last two columns in microseconds. Release refers to
the seat actually reused. The first sender was its owner in all
five fully matched cases.

| Order | Watches | First final attempt | Peer EOF | Released | Verified | Release to accept µs | Accept to verified µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 1 | 998.514 | 1002.244 | 1002.255 | 1002.704 | 12.809 | 436.044 |
| Forward | 2 | 994.675 | 996.847 | 996.855 | 997.476 | 218.222 | 402.745 |
| Forward | 4 | 1019.904 | 1022.138 | 1022.181 | 1023.701 | 15.633 | 1504.521 |
| Reverse | 4 | 1092.547 | 1099.338 | 1099.346 | 1102.848 | 103.712 | 3397.594 |
| Reverse | 2 | 1075.502 | missing | 1202.302 | 1206.522 | 297.257 | 3922.770 |
| Reverse | 1 | 1591.761 | 1595.728 | 1595.738 | 1596.336 | 51.416 | 546.619 |

The first row is a useful failure. The old client verified the
closing reply at 999.033 ms, then began closing at 1000.778 ms.
The cap still includes that closing connection. Even a zero-cost
accept at release would have missed the deadline.

Reverse two-watch is a separate failure. The raw waiter mark names
the same seat and predecessor as the closing client's earlier marks.
The server recorded output shutdown at 1077.234 ms. The client
verified at 1196.588 ms and closed between 1197.094 and 1197.447 ms.
Release came 125.068 ms after shutdown. The EOF field is zero.
The 100 ms drain could have expired. The recording cannot identify
the branch that released the slot. Do not synthesize an EOF from
the client close. The original replay rejects the reverse file
and produces no Vigil trace. The reverse two-watch row above shows
raw offsets only. [Regression tests](test_vacant_trial.py) require
that rejection and separately check all six reverse client histories.

Process CPU is ms for the trial, RSS is peak server KiB. Pairs
are plain / marked. The final columns sum excess sleep and elapsed
time between send return and verification for the first final
sender's preceding 39 exchanges on the marked build. Both include
scheduling. Eight workers shared CPUs 0 and 1 with the client.

| Order | Watches | Wait ms | Server CPU | Driver CPU | RSS | Excess sleep ms | Replies ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 1 | 988.323 / 1002.704 | 63.659 / 57.489 | 106.106 / 66.393 | 2676 / 2792 | 13.540 | 8.564 |
| Forward | 2 | 1033.322 / 997.476 | 62.962 / 59.902 | 73.012 / 59.693 | 2836 / 2924 | 11.570 | 9.756 |
| Forward | 4 | 1018.412 / 1023.701 | 97.838 / 141.119 | 90.327 / 119.276 | 3128 / 3212 | 13.947 | 27.970 |
| Reverse | 4 | 1493.334 / 1102.848 | 558.789 / 235.388 | 480.981 / 350.311 | 3156 / 3220 | 34.446 | 72.273 |
| Reverse | 2 | 1005.541 / 1206.522 | 74.054 / 240.091 | 79.146 / 272.138 | 2844 / 2936 | 51.169 | 49.416 |
| Reverse | 1 | 2274.076 / 1596.336 | 868.456 / 559.521 | 910.432 / 667.534 | 2708 / 2824 | 151.365 | 195.066 |

The separate [ordinary split gate](vacant-split.jsonl.gz) passed
**0/12**, including six without client tracing. In all six traced
cases, the first final suffix attempt already exceeded one second.
That still leaves earlier server processing on the critical path.
The [public and handover checks](vacant-gates.txt) passed at all
three widths. The store passed [12 full](vacant-full.jsonl) and
[eight uneven](vacant-skew.jsonl) cases with 512 successful GETs
after each wave. With 65 arrivals the slowest waits were 328.623,
341.782 and 277.014 ms at one, two and four watches. All 84 ordered
pairs, three EOF checks and 384 interleaved replies passed.

## What is checked

The watch remembers its last occupancy sample. An empty accept,
a held reservation or an error leaves the usual registration or
retry logic responsible for future arrivals. A successful fill
refreshes the deadline and clock before polling. It can avoid
waiting for listener readiness. The watch still polls for work.
The diagnostic copies the path bit to the accepted guest and
checks consistency across its requests. It cannot count failed
attempts from successful guest records.

Reviewer blood_hot ran the [emitted watch](test_vacant_probe_native.py)
and reservation guard with scripted effects on 384 [Lean](VacantProbe.lean)
inputs and five sequences. Seven mutations failed, including a
stale deadline and a skipped reservation. Reviewer admission_model
checked [428 TLC states](VacantProbe.tla) and ten mutations for
one turn, two original occupants and a sticky wake. This assumes
working registration or a retry timer, eventual wake delivery
and no concurrent stop during the modeled turn. It gives no
latency bound. [Vigil](../../../../spec/vigil/refill_turnover.vigil)
checks three refill scenarios and three mistakes. Only seat order
and the original deadline are connected to [forward marks](vacant.trace).
The probe scenarios are separate model checks.

## Repeat

Use the [seat setup](turnover_seat.md#repeat), exclusive timing
lock, Blood 0.0.19 and fresh output paths. Add `--reverse` on
the independent build. For offline replay omit `--capture` and
its arguments. Forward exits 1 for the deadline. Reverse stops
at the missing EOF. The separate split replay also exits 1.

```bash
m=bench.blood.current_refill.global_watch
python -B -m "$m.vacant_probe" "$out/plain"
python -B -m "$m.vacant_probe" "$out/marked" --marked
python -B -m "$m.vacant_probe" "$out/store" --store
taskset -c 0,1 python -B -m "$m.vacant_trial" "$out/vacant.jsonl.gz" --capture "$out/plain" "$out/marked" --trace "$out/vacant.trace"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --vacant-probe --binary "$out/plain"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --vacant-probe --binary "$out/plain" --split "$out/split.jsonl.gz"
pin=cbeeb3959beb40e209b8995c803bf94b575ed311c332a75af8acac47eb5556bf
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
model=spec/vigil/refill_turnover.vigil
"$VIGIL" check "$model"
"$VIGIL" mutants "$model"
"$VIGIL" judge "$model" "$out/vacant.trace" --unit ms
python -B -m unittest "$m.test_vacant_trial" "$m.test_vacant_probe_model" "$m.test_vacant_probe_native" "$m.test_turnover_seat"
```
