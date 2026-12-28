# How much of the second is left when the waiter gets a seat?

RFC 9112 §§9.3.2 and 9.6 require ordered replies and define an
announced close. In #303 a new request prefix protects the incumbent.
The local eight-slot cap includes closing peers. Before crediting
a handover, match the actual old and new connections in that slot.
Keep the unrounded wait from connect start through verified reply
strictly below one second. Never assume the earliest final sender
freed the seat, or that the caller recorded close returning before
the server read EOF.

Replay [the guarded handovers](turnover.md). Add a separate native
diagnostic with the source port and the server's zero-byte read in
the drain loop. Keep the same split workload, eight workers and one,
two or four watches. Check response order, all incumbents, waiter
identity, vacancy, acceptance and the unchanged deadline. Test
whether the waiter could already be late before the server saw EOF.
Keep both orders including all misses, without regrading any capture.

## Decision

Keep the current handover rule. **All eight missed waits in these
12 checks were already late before the earliest final send attempt.**
On the six instrumented waits the server released the slot 6–187 µs
after observing EOF. Speeding that step alone cannot rescue any of
these eight misses. The earlier [1000.271 ms miss](receive_spare.md)
had a timely attempt on a different build. It remains unexplained.

[Forward](seat.jsonl.gz) and [reverse](seat-reverse.jsonl.gz)
each compare the original guarded example and a marked copy.
Reviewer rattle_watches independently built the identical diagnostic
from b4d5bb0d plus [the build script](seat_build.py) and ran reverse.
All 3,948 responses passed the existing HTTP checks. Each order
returns 1 on the original admission deadline. A read of the reverse
file before capture finished got EOF. We replayed the completed
file without repeating traffic.

The clocks below are in milliseconds from waiter connect start.
Owner means the old connection in the seat assigned to this waiter.
The first send column takes the earliest last suffix across all
eight connections. EOF is the server's clock immediately after
reading zero during the drain. Accepted is the timestamp the
listener gives the new guest after a successful accept.

| Order | Watches | First send | Owner send | Server EOF | Slot free | Accepted | Reply verified |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 1 | 1054.595 | 1054.595 | 1057.477 | 1057.487 | 1057.611 | 1060.075 |
| Forward | 2 | 987.735 | 987.735 | 988.767 | 988.773 | 988.789 | 989.525 |
| Forward | 4 | 1020.192 | 1020.192 | 1022.478 | 1022.664 | 1022.758 | 1024.377 |
| Reverse | 4 | 1135.289 | 1135.289 | 1138.937 | 1139.001 | 1139.241 | 1144.233 |
| Reverse | 2 | 995.831 | 995.831 | 997.638 | 997.647 | 997.665 | 998.108 |
| Reverse | 1 | 1053.502 | 1055.339 | 1075.210 | 1075.220 | 1075.409 | 1076.425 |

**One watch in reverse** is the useful counterexample. The actual
owner attempted its last suffix 1.837 ms after the first sender.
Blood attempted output shutdown by 1061.875 ms. The client verified
that closing reply at 1071.953 ms and began closing at 1073.331 ms.
In every marked case the server observed EOF within the caller's
close interval. In this one, even the waiter's reply was verified
before the caller recorded close returning at 1077.152 ms. A client
timer around close cannot stand in for the server's release clock.

Each cell below gives plain then marked. CPU is process time in ms
for this workload. RSS is the server's peak in KiB. Excess sleep
and send-return through verification are elapsed ms over the first
final sender's 39 preceding exchanges. They include scheduling and
can overlap other clients' work. All processes shared CPUs 0 and 1.

| Order | Watches | Wait ms | Excess sleep | Send return to verified | Server CPU | Client CPU | RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 1 | 1507.431 / 1060.075 | 230.438 / 38.156 | 275.182 / 36.871 | 388.623 / 125.190 | 508.217 / 152.645 | 2724 / 2812 |
| Forward | 2 | 1004.109 / 989.525 | 12.095 / 4.913 | 17.800 / 16.107 | 66.739 / 118.769 | 75.469 / 123.076 | 2836 / 2948 |
| Forward | 4 | 1005.120 / 1024.377 | 50.335 / 16.537 | 52.144 / 31.391 | 134.951 / 123.792 | 146.110 / 111.637 | 3152 / 3176 |
| Reverse | 4 | 996.564 / 1144.233 | 9.090 / 79.914 | 13.702 / 68.759 | 74.413 / 242.553 | 57.994 / 198.805 | 3120 / 3264 |
| Reverse | 2 | 1181.788 / 998.108 | 76.604 / 11.298 | 72.081 / 10.524 | 285.888 / 84.374 | 218.575 / 92.487 | 2840 / 2908 |
| Reverse | 1 | 992.415 / 1076.425 | 5.717 / 27.929 | 9.832 / 22.358 | 39.889 / 145.370 | 57.551 / 217.419 | 2728 / 2752 |

In three misses the actual sleep intervals alone, less each client's
own head start, exceeded the wait budget on all eight paths. The
other five need earlier exchange and scheduling measurements.
Changing server work could change those schedules too. One launch per
configuration, extra lookup and logging costs, shared CPUs and timing
variation prevent any speed comparison.

## What ties the clocks together?

The [earlier diagnostic](turnover_build.py) used sequential initial
GETs and the triple of watch, place and acceptance time. All six
archived predecessors also matched in an independent reconstruction.
Two clients announced a close on the older reverse two-watch launch.
The second attempted its final suffix after the waiter was accepted.

Following blood_hot's review, the new diagnostic additionally uses
the existing example's address provider to read the source port on
accept, with the address cap still zero. It stores the EOF timestamp
in the table under the slot lock and consumes it once on the next
successful admission. A timeout or read error cannot set that mark.
Blood 0.0.19 refused providing Posix inside a worker. The corrected
build wires it at main, adds the worker requirement after the
original log transformation, and leaves the library unchanged.

[Replay](turnover_seat.py) retains the earlier checks and requires
unique client ports, eight distinct occupied seats, stable lifetime
metadata across requests, and the exact waiter port and predecessor.
The client and server use the same monotonic clock on loopback.
This witness expects dispatch after each final attempt and an EOF
during drain. A timeout path or already running worker would need
separate treatment. We cannot locate the packet on the wire or
derive a universal bound on scheduling.

[Lean](TurnoverSeat.lean) proves that a late predecessor attempt,
release or acceptance implies a late verification under the checked
ordering. It also proves that flooring the elapsed ns to ms preserves
the strict deadline at 999 versus 1000. [TLC](TurnoverSeat.tla)
explored 97 states with two occupied seats in different watches,
one replacement and one release per incumbent. It caught six
mutations and reached both schedules where a later closer wins.
This is a safety check with no fairness or clock guarantees.

[Vigil](../../../../spec/vigil/refill_turnover.vigil) judged the
[forward](seat.trace) and [reverse](seat-reverse.trace) marks. All
six seat orders held. Four violated admission. The first attempt to
model premature acceptance put both events in one step and failed
to expose the inversion. A full tick between them exposed it.
The raw [tests](test_turnover_seat.py) retain a one-nanosecond
inversion inside a tick and reject it before projection. They also
reject crediting an unused reconnect port, a stale predecessor,
a different watch, missing EOF and backdated dispatch. A successful
judge invocation reproduces the recorded violations.

## Repeat

Use the [native setup](natural_vacancy.md#repeat), Blood v0.0.19,
the exclusive timing lock and a new output directory. Build Vigil
as in its README and set `VIGIL` to its executable. Run each order
separately, appending `--reverse` to capture and replay and using
fresh filenames. For offline checks skip builds and capture, use
the archived file and choose a new output trace. Both archived
replay commands are expected to exit 1.

```bash
m=bench.blood.current_refill.global_watch
model=spec/vigil/refill_turnover.vigil
python -B -m "$m.build" "$out/plain" --example
python -B -m "$m.seat_build" "$out/marked"
taskset -c 0,1 python -B -m "$m.seat_capture" "$out/seat.jsonl.gz" "$out/plain" "$out/marked"
python -B -m "$m.turnover_seat" "$out/seat.jsonl.gz" --trace "$out/seat.trace"
"$VIGIL" check "$model"
"$VIGIL" mutants "$model"
"$VIGIL" judge "$model" "$out/seat.trace" --unit ms
python -B -m unittest "$m.test_turnover_seat" "$m.test_turnover_seat_model" "$m.test_turnover" "$m.test_service"
```
