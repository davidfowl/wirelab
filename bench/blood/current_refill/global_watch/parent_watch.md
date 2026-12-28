# Who starts accepting when the listener is already queued?

Local #303 policy. Exactly one worker starts a watch for each room,
without changing its size or any request, retirement or shutdown rule.
An upload can wait without a worker. A new GET must still receive a
verified reply. Preserve the separate strict one-second admission check.

[The partial-upload control](head_spare.md) saw four connect calls
take over a second. Three were number 130 on a listener with backlog
128. Check whether a waiting queue and a TCP retry accompany that
delay. Observe only the test's own Linux loopback sockets. Keep eight
workers, 512 aggregate connections, 128 MiB shared body budget and
one inherited listener with backlog 128. Compare one, two and four
watches using the identical 160 uploads and two GETs on client 161.
Measure immediately after launch and after 300 ms in separate processes.
The earlier observations stand whether or not the event repeats.

Start from [the armed build](armed_idle.md). The caller forks the
lower half of the worker range and continues through the upper half.
Index zero starts the watch today. Give that job to the last worker
instead. This removes a dependency on running the forked children.
It does not guarantee that the caller wins scheduling or that
another worker cannot acquire the newly published watch. Expect
fewer long connects if launching the watch late dominates. Keep both
orders, every failure and the existing slot and reuse tests.

## Which connection waited?

In [forward](parent-queue.jsonl) and [independent reverse](parent-queue-reverse.jsonl)
we saw four long connects in 3,864 attempts. Each was upload 130.
In each instance Linux reported 129 unaccepted connections just
before the attempt, one client retransmission before its first
write and zero queued just after connect. All four occurred with
no initial delay. Five samples at exactly 128 had no retry.
The [replay test](test_parent_watch.py) checks this association only
for the recorded traces. Times below are ms.

| Order | Build | Watches | Connect 130 | Fresh connect through GET | First connect through GET |
| --- | --- | ---: | ---: | ---: | ---: |
| Forward | Armed | 2 | 1001.884 | 2.577 | 1012.372 |
| Reverse | Armed | 2 | 1026.244 | 0.626 | 1032.965 |
| Reverse | Caller | 1 | 1004.952 | 0.528 | 1009.969 |
| Reverse | Armed | 1 | 1031.531 | 5.233 | 1049.706 |

The queue can fill before the first HTTP exchange. A retransmission
during connection setup accounts for the shape of these waits. The
new build still had one. Changing the starting worker cannot bound
how soon a new process will run. The earlier 300 ms pause that still
saw a stall remains a counterexample to relying on startup delay.

[Probe](queue_probe.py) keeps one additional non-inherited duplicate
of the listening socket for observation. As in [the failover
check](../../../../tests/library/activation/failover/run.py), use
Linux TCP_INFO on a listening socket. Read native u32 fields at offsets
24 and 28 for pending and backlog. On the freshly connected client,
read total retransmissions at 100. No HTTP data has been sent on
that socket. Each tcp row contains pending before, timestamp, client
retransmissions, pending after and timestamp. The existing connect
interval lies between those timestamps. Observations add work and
are not atomic with the connect, accept or TCP stack decisions.
They cannot locate a packet drop or attribute past unobserved waits.
The duplicate also prevents inferring listener lifetime at shutdown.

Each group has four launches. Median CPU times cover the whole
partial-upload control including the probes, the second GET and
the 160 resumed uploads with successors. The initial delay is excluded.
Peak RSS includes startup. The fresh client is number 161.

| Build | Watches | Worst fresh ms | Server CPU ms | Client CPU ms | Median peak KiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Armed | 1 | 49.216 | 30.833 | 28.782 | 3228 |
| Caller | 1 | 41.660 | 15.545 | 17.411 | 3186 |
| Armed | 2 | 45.221 | 18.675 | 14.812 | 3350 |
| Caller | 2 | 37.940 | 25.225 | 28.574 | 3388 |
| Armed | 4 | 45.122 | 16.336 | 14.801 | 3580 |
| Caller | 4 | 53.909 | 20.871 | 30.403 | 3656 |

## Does this qualify?

No. Preserve [10/12 split passes](parent-split.jsonl.gz) and
[2/12 in reverse](parent-split-reverse.jsonl.gz). Both exit 1.
All six traced misses ran out of time before any final suffix
attempt, at [rounds](cutoff.md) 35, 40, 6, 21, 33 and 39.
Six more misses were untraced. These connections were already open
when the waiter arrived. The burst of 160 uploads is a separate
control. It cannot explain the split failures.

[Full](parent-full.jsonl) and [uneven](parent-skew.jsonl) passed
20/20 with 512 reuses each. [First idle](parent-first-idle.jsonl)
passed 3/3 and [public admission and handover](parent-gates.txt)
passed 6/6. The store passed 84 ordered pairs, three EOF checks and
384 interleaved replies. Reviewer rattle_watches independently
rebuilt the example byte-for-byte and ran both reverse orders.

## Which worker starts the watch?

[The change](parent_watch.py) leaves the two recursive calls, join,
retry loop and cancellation checks intact. As reviewer blood_hot
checked, both paths start the room with indices from zero through
the worker count minus one. Each direct recursive call preserves
the upper endpoint. [Lean](ParentWatch.lean) proves the unique
index for positive worker counts and generates the eight caller
indices for the [native test](test_parent_watch.py). It retains the
generated fork and join. The poll setup records the selected index
and thread instead of opening sockets. The service loop becomes a
counter. Reverting the index, starting twice and losing an odd leaf
each hit their expected assertion. Blood 0.0.19 refused the initial
non-generic test and executable with `bad_callback`. Keeping the
generic handler parameter resolved that. The test also needed the
compiler's actual assertion wording. The real server built directly.

[TLC](ParentWatch.tla) explored 1,186 distinct states for each
policy with one through eight workers. After three forks and just
the caller reaching leaf seven, only the new policy had entered
startup. Five deliberate faults broke invariants. [Vigil](../../../../spec/vigil/refill_news.vigil)
checked the two-worker schedule in 27 states and caught both faults.
Assume successful forks, validated positive counts and no cancellation.
Neither model guarantees poll creation, fairness or time to accept.
No build marks were judged.

## Repeat

Use [the native setup](natural_vacancy.md#repeat) with an exclusive
timing lock and a fresh absolute output directory. Both new builds
passed native check and lint with existing advice. For the last two
commands add `--reverse` with new filenames for reverse order.
Omit `--capture` and its binaries or `--binary` and its argument for
offline replay.

```bash
m=bench.blood.current_refill.global_watch
pin=9fa810a1eaa92713de3c35caf47c792d2041faec97423b7c1ddc3f633196e359
python -B -m "$m.armed_idle" "$out/armed" --example
python -B -m "$m.parent_watch" "$out/example" --example
python -B -m "$m.parent_watch" "$out/store"
python -B -m unittest "$m.test_parent_watch" "$m.test_parent_watch_model" "$m.test_head_spare" \
    "$m.test_eighth" "$m.test_held_prefix" "$m.test_cutoff" "$m.test_close_paths"
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.first_idle" "$out/idle.jsonl" --capture "$out/example" --parent-watch
taskset -c 0,1 python -B -m "$m.vacancy_gate" --parent-watch --binary "$out/example"
taskset -c 0,1 python -B -m "$m.queue_probe" "$out/queue.jsonl" --capture "$out/armed" "$out/example"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --parent-watch --binary "$out/example" --split "$out/split.jsonl.gz"
```
