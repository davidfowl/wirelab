# When should a busy watch ask a second helper?

In [the Date experiment](calendar_cache.md) Blood averaged less than
one server core on concentrated demand even with eight workers.
[The existing floating workers](README.md#can-one-room-use-workers-from-the-whole-listener)
help with that case. But the donor can send four hints before serving
its first guest. Another helper may find an empty stack by the time
it gets the room lock. Test sending just one hint first. Ask another
helper only if a worker has already found work and the room still
has enough for another eight visits.

Keep the four local workers and four helpers, the four-entry hint
channel, the existing 16-event grouping, the shared request budget
and all admission rules. Preserve RFC 9112 §9.3.2 order on each
socket. A message carries a room index and a remaining budget. It
never carries a socket. The local worker starts with the same offer
budget, at most four. Publish the watch first. A helper may issue
one successor after its first successful pop, outside the lock
before service. Limit the new budget to the smaller of the previous
budget minus one and the remaining ready count divided by eight.
A failed send leaves the helper in charge of the guest it took.
Stop after eight attempts per message. An old hint can still help a
new batch in the same room but cannot renew its original budget.

Expect less work for the donor. The risk is a slower start to
parallel service, especially with concentrated demand. Compare
directly with the original floating workers and pinned Hyper, on
both concentrated and spread demand. Keep all previous thresholds
and failure records. Use the [all-active gate](SCALE.md) separately.
Only the disposable four-watch store changes. No shipping change.

## Did a request for help reach a different worker?

In [one controlled burst](relay-marks.json), a single helper accounted
for all 81 recorded helper visits. Of these, 49 came from successor
hints. A worker can ask for more help and consume its own message
when it loops back. This test establishes that the new path ran. It
does not establish parallel service or a throughput gain.
The [independent repeat](relay_route.md#results) used three helpers
with a peak of two overlapping visits on the same binary.

[The instrumented build](relay_marks.py) records the parent's budget
with each hint, then emits the helper, room, seat, parent, budget,
attempt and clock bounds around service. Stage one GET on each of
192 already warmed sockets while the test subprocess alone is stopped.
Resume it, check every distinct one-byte body, then check reuse on
each original socket. All 576 replies including setup passed.
Only complete helper visits between the start of staging and checking
the last burst reply enter the count. Check all intervals for overlap
on the same helper or seat. Another helper may have popped nothing
or finished outside the interval. The staging, records and two-CPU
placement affect scheduling. This is a reachability test only.

[Unmarked full admission](relay-full.jsonl) passed 12/12 and
[uneven admission](relay-skew.jsonl) passed 8/8. The last of 65
arrivals waited 442, 261 and 258 ms with one, two and four watches,
respectively. All three preserved the identities of the oldest
departures and 512 reuses. All 84 ordered pairs, three EOF cases
and 384 interleaved replies passed. This does not address the
[existing public split deadline misses](calendar_cache.md).

## Which limits hold?

[The implementation](relay.py) snapshots the length after removing
a guest under the existing aside mutex. It releases that lock before
sending or serving. The owner can reclaim the watch in between.
The shared channel holds only hints. A stale message must take a
current guest under the mutex to be useful.

[Lean](Relay.lean) bounds a chain from one donor publication to
four send attempts and 32 pop attempts, even when a helper takes
work from a later batch. The proof assumes the per-message loop
bound, one successor at most and the same budget function.
[Native checks](test_relay.py) compare 170 decisions and exercise
the emitted helper loop, mutex and full four-entry channel with
25 tagged guests. A counter replaces service and cancellation is
disabled. Counting a second offer, trying a ninth pop, changing the
room, miscounting remaining work and two budget errors are caught.
The trace checks reject overlapping visits and nondecreasing budgets.

[TLC](Relay.tla) explored 81,018 distinct states with two helper
roles after the initial message, 15 remaining guests and one possible
new batch of 31. It caught six [controls](test_relay_model.py) and
found a schedule holding guests 15 and 46 across batches. It assumes
serialized pops, models send refusal as a choice and does not assign
different physical workers to the two roles. [Vigil](../../../../vigil/models/refill_news.vigil)
checked a local drain during the first relay and a refused send.
Its four mutants lost the guest, counted before removal, repeated an
offer or changed rooms. No fairness, deadline or shutdown guarantee.
The scenarios have no judged build marks.

## Repeat

Use the [native environment and isolated loopback](SCALE.md).
Set `TLC_JAR` to the pinned checker. Keep the temporary builds and
captures separate. Each destination for a new record must be fresh.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
pin=b4b0ad6283058c050d1a47bfd1180c3092366cdf2b75ee084a490ceb4c9c6b9b
python -B -m "$m.relay" "$out/relay"
python -B -m "$m.relay_marks" "$out/marked" --build
taskset -c 0,1 python -B -m "$m.relay_marks" "$out/marks.json" --capture "$out/marked"
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/relay"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/relay" --sha256 "$pin"
done
python -B -m "$m.relay_marks" "$d/relay-marks.json"
python -B -m unittest "$m.test_relay" "$m.test_relay_model"
vigil/bin/vigil check vigil/models/refill_news.vigil
vigil/bin/vigil mutants vigil/models/refill_news.vigil
```

Use the original [floating control](floating.py) for a future
matched performance comparison. The rate, CPU, scheduling, exchange
and PSS comparisons are pending. Keep this off the shipping path.
