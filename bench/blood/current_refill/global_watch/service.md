# How much time could a faster request path recover?

In the eight-seat #303 split test, the next request has started
before the previous reply is consumed. Under the local admission
rule the worker cannot give up that seat. Preserve every checked
reply in RFC 9112 §9.3.2 order and keep the strict one-second gate.

For each incumbent compare the client's attempt and verification
times with worker entry, head readiness, encoded response and
return from the send branch. Associate each server lifetime with
the sequential initial GET, then check every sequence. Keep the
new waiter's exchange separate. Reject an ambiguous association.

If the entire observed head-to-encoded interval disappeared and
every other measured duration stayed fixed, would even the fastest
incumbent attempt its last suffix before one second? This is an
accounting exercise on observed paths. Replay both instrumented
and plain binaries to expose variation and possible observer cost.
Do not subtract any interval from the gate.

## The first suffix still arrives too late in the calculation

In each marked miss, even removing **everything from the call to
a worker through preparation for output** would have left every
incumbent late on its observed schedule. In two of the three misses,
even zeroing all 39 preceding exchanges would have left each client
late. A faster parser alone has little leverage on those traces.

The [forward](service.jsonl.gz) and independently rebuilt
[reverse](service-reverse.jsonl.gz) trials use the same two CPUs,
eight workers and eight seats. All times below are milliseconds.
Wait is the actual delay through verification of the waiter's reply.
The last four columns give the earliest final suffix attempt across
all eight owners in the marked trial. Recompute that minimum after
subtracting each owner's own intervals. The columns represent
separate calculations and each includes all preceding sleeps.

| Order | Watches | Plain wait | Marked wait | Actual attempt | Remove preparation | Remove call to output start | Remove whole exchanges |
|---|---:|---:|---:|---:|---:|---:|---:|
| Forward | 1 | 1103.472 | 1248.485 | 1243.828 | 1241.949 | 1218.502 | 1016.563 |
| Forward | 2 | 1272.149 | 998.548 | 996.982 | 996.468 | 994.677 | 979.222 |
| Forward | 4 | 971.604 | 1090.423 | 1086.940 | 1086.493 | 1084.103 | 1000.892 |
| Reverse | 4 | 1095.104 | 973.962 | 973.223 | 972.579 | 970.770 | 958.054 |
| Reverse | 2 | 1014.409 | 1074.255 | 1068.089 | 1062.374 | 1055.353 | 995.761 |
| Reverse | 1 | 1065.240 | 992.499 | 989.540 | 988.856 | 987.755 | 972.159 |

Five plain waits missed. In reverse with two watches, the first
final send began at 992.023 ms with 22.386 ms still to run.
That miss needs separate attention. Neither the plain capture nor
the adjacent marked launch locates the accept in that interval.
The other four plain misses already reached the limit before any
final send. There are too few pairs to rank the watch counts or to
deduce an effect of logging. No shipping changes.

| Order | Watches | Server CPU ms plain / marked | Driver CPU ms plain / marked | Peak RSS KiB plain / marked |
|---|---:|---:|---:|---:|
| Forward | 1 | 150 / 245 | 244 / 306 | 2728 / 2816 |
| Forward | 2 | 310 / 70 | 318 / 74 | 2872 / 2884 |
| Forward | 4 | 162 / 219 | 226 / 201 | 3128 / 3160 |
| Reverse | 4 | 166 / 100 | 163 / 115 | 3148 / 3156 |
| Reverse | 2 | 104 / 139 | 232 / 141 | 2832 / 2900 |
| Reverse | 1 | 95 / 41 | 218 / 81 | 2736 / 2788 |

## Who was running?

[The diagnostic](service_build.py) uses the guarded Blood 0.0.19
example on e19c5f8a. For the 320 follow-ups per wave, the
[replay](service.py) splits the interval from the driver's attempt
to its verified reply at four worker timestamps.

1. The call stamp is `guest.called`, set on dispatch or a pending
   report at return. Time before it includes sending and polling.
2. Worker entry precedes the adjustment for time spent in the queue.
3. Head readiness follows `await_head` returning Request. Parsing,
   application work, handover decisions and encoding follow.
4. Output starts immediately before `match encoded`. The interval
   through verification includes send work, loopback and the driver.

The extra clock after the output branch can precede a deferred
write. It precedes flush and does not prove wire delivery. In
183 of 1,920 follow-ups the client verified the reply before
that clock was read. The replay keeps this duration separate.
Across the three marked misses the first finisher spent 171, 64
and 59 ms from output start to verification over 39 exchanges.
Of those, 164, 63 and 54 ms respectively fell after the extra
clock. These times do not identify which process was scheduled.
The log is written after service returns and can affect the next
cost estimate.

[Lean](Service.lean) checks each measured time partition and the
arithmetic bound under a fixed lead and unchanged remaining durations.
Changing one stage can change later scheduling, so the calculation
cannot predict a new run. The association assumes a shared monotonic
clock, distinct acceptance timestamps and one request per logged visit.
All six marked runs had nine distinct lifetimes, eight sequences of
41 and one waiter. Missing or duplicate marks, a second request in
one visit, reversed clocks and an early call fail [the
controls](test_service.py). A different but plausible stamp between
the same two observations can survive them.

## Reproduce

Use fresh destinations and the same timing lock, pins and toolchains
as [the placement trial](placement.md). Add `--reverse` to capture
and replay the other order. The plain server has no worker logging.
Both clients record the existing split trace. Both orders exit 1 on
the original unrounded deadline.

```bash
m=bench.blood.current_refill.global_watch
flock "$lock" python -B -m "$m.build" "$out/plain" --example
flock "$lock" python -B -m "$m.service_build" "$out/marked"
flock "$lock" taskset -c 0,1 python -B -m "$m.service" "$out/service.jsonl.gz" --capture "$out/plain" "$out/marked"
flock "$lock" python -B -m "$m.service" "$out/service.jsonl.gz"
flock "$lock" python -B -m unittest "$m.test_service"
```
