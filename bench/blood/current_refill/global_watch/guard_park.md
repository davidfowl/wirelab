# Does the watchdog need to poll an empty handoff?

In the [split traces](wake_budget.md) the first 39 exchanges have
long gaps while clients pause. At four watches the watchdog in each
room may keep scheduling one-millisecond timers even after a worker
has taken back its watch. Try removing just those idle ticks in
the disposable [prefix mirror](prefix_mirror.md) adapter.

Local policy for #303. A zero stamp requires no timer. Announce
sleep, recheck the stamp and shutdown flag, then wait for the
existing wake if both are clear. Publication with a nonzero stamp
and watch closure must still wake a sleeper. A nonzero stamp keeps
its one-millisecond watchdog interval, offer and takeover rules.
Keep admission checks at one, two and four watches, eight workers, shared
limits, the one-second gate and RFC 9112 §§9.3.2 and 9.6 behavior.
No scheduling or HTTP changes on the client.

Check timer counts on controlled empty turns and force a publication
in each gap of the sleep protocol. Keep any new misses in both
admission orders. Earlier sleep can cost additional wake writes on
busy connections. This experiment cannot rank throughput.

## What changed

The [patch](guard_park.py) removes the quiet counter and previous
stamp from the example and store at e19c5f8a. Zero means the watch
is being used or has its initial unadvertised stamp at startup.
Only a positive stamp asks the watchdog to track elapsed time.

In the [native poll fixture](test_guard_park.py) a guard starting at
zero made **four timed waits before parking with the old loop and
zero with this change**. The fixture extracts the sleep branch,
the real poll registration, publication, retake and shutdown wake.
It injects events on one thread before announcing sleep, between
announcement and recheck, and after the last check before poll.
It also publishes twice with a retake in between. It caps the test
wait at 100 ms and requires an actual wake when polled. Restoring
the previous delay, dropping either recheck or omitting publication
wakes failed. This counts controlled calls, not server wakeups
during the HTTP tests.

[Lean](GuardPark.lean) checks the order needed for a persistent
publication or shutdown to be observed or signalled after arming.
Twelve clock vectors exercise the emitted native predicates,
including exactly one millisecond. Changing the comparison to
strictly greater fails. This arithmetic assumes no u64 overflow.

[TLC](GuardPark.tla) explored 877 distinct states for one guard,
two publications, retakes and closure. A worker may have cleared the
sleep flag but still owe a wake even after a later worker publishes.
Discarding that wake as stale fails, as do five other
[controls](test_guard_park_model.py). With a sticky wake and weak
fairness for the guard and pending notifications, TLC also checked
eventual return from a needed wait and exit after closure. Removing
notification fairness admits a stuttering counterexample. The model
abstracts positive-stamp turns as finite. No bound on wake time,
cancellation or poll failure is established.
[Vigil](../../../../spec/vigil/refill_news.vigil) model checked
one publication against sleep in 160 states. Late announcement
and skipping the recheck both failed. No build marks were judged.

## What happened on sockets

The [full](park-full.jsonl) and [uneven](park-skew.jsonl) admission
fixtures passed all 20 cases with 512 verified reuses each. So did
84 ordered pairs, three EOF checks, 384 interleaved replies, all
[six public and handover checks](park-gates.txt) and
[three first idle returns](park-first-idle.jsonl).

The [forward order](park-split.jsonl.gz) missed six of 12 waits.
Four misses were untraced. With one watch every final suffix attempt
was already late in the traced miss. With two watches the first
attempt and the only announced closing reply came from different
clients. Elapsed ms from waiter start, with zero-based client indices.

| Client | Final send attempt | Send returned | Reply verified | Close announced |
| --- | ---: | ---: | ---: | --- |
| 3 | 996.847 | 1001.854 | 1002.006 | No |
| 1 | 997.366 | 997.484 | 1000.490 | Yes |

The waiter finished at 1002.218 ms. The gap after client one's
send returned includes client scheduling and verification. Neither
a send return nor reply verification timestamps a server action.
No trace here identifies the instant a vacancy opened.

Each row below covers four launches. The CPU columns give process
medians in ms and memory is median peak server RSS in KiB.

| Order | Watches | Passes | Worst wait ms | Server CPU ms | Client CPU ms | Peak KiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 1 | 2 | 1028.446 | 52.871 | 78.092 | 2708 |
| Forward | 2 | 1 | 1023.071 | 68.851 | 73.486 | 2838 |
| Forward | 4 | 3 | 1082.124 | 81.619 | 68.763 | 3134 |
| Reverse | 1 | 1 | 1048.969 | 77.337 | 110.017 | 2680 |
| Reverse | 2 | 2 | 1050.425 | 75.910 | 82.241 | 2818 |
| Reverse | 4 | 1 | 1010.263 | 81.578 | 77.683 | 3108 |

An independent rebuild of 8c36a98b matched the example digest
`d07496702a637974770f5a9d75ee56008dafb94df9bdcbc05840620a1161f9b6`.
All three native and Lean tests passed. The [reverse order](park-split-reverse.jsonl.gz)
missed eight of 12 waits. On the five traced misses the first final
attempt came at 1001.146, 1015.517, 1022.134, 1042.100 and 1000.138 ms.
The waiter needed another 3.922, 34.908, 1.937, 6.845 and 10.125 ms
respectively. The measured client sleeps alone forced none of these
misses. Both replay commands exit 1. Keep the shipping loop unchanged.

## How often do the first sender and closing client differ?

The [offline check](test_close_paths.py) follows each client's own
send attempt, send return and verified reply through 25 saved orders
across 13 builds. Of 300 waits, 163 passed and 137 missed. Of those
misses, 72 were untraced and 56 had no final attempt before one second.
Of the remaining nine, the first sender did not see a closing reply
in three. Three of the nine had multiple closing replies.

For one of the nine, no closing client's final send had returned
by the deadline. In four, a send had returned but no closing reply
had been verified. In four, at least one closing reply had already
been verified. Moving one send return in memory from the deadline
to one nanosecond earlier changes its classification and leaves
the missed deadline intact. These are observations of the clients.
They cannot establish which server slot the waiter received. The
orders exercise different code and conditions, so the counts describe
these records only.

## Repeat

Use the [native setup](natural_vacancy.md#repeat) and fresh
destinations. Use the exclusive timing lock on loopback and preserve
both orders. For the independent capture add `--reverse` to the
split command. Run replays separately to keep their exit codes.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
pin=5c982f0668038370d633bdaeaf9f153e2937d766308cecf7c3fdd6df0cc86116
python -B -m "$m.guard_park" "$out/store"
python -B -m "$m.guard_park" "$out/example" --example
python -B -m unittest "$m.test_guard_park" "$m.test_guard_park_model" "$m.test_close_paths"
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.first_idle" "$out/idle.jsonl" --capture "$out/example" --guard-park
taskset -c 0,1 python -B -m "$m.vacancy_gate" --guard-park --binary "$out/example"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --guard-park --binary "$out/example" --split "$out/split.jsonl.gz"
python -B -m "$m.vacancy_gate" --guard-park --split "$d/park-split.jsonl.gz"
python -B -m "$m.vacancy_gate" --guard-park --split "$d/park-split-reverse.jsonl.gz" --reverse
```
