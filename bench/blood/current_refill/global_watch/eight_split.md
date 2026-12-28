# Which part of the one-second admission wait is shared?

Local #303 policy, RFC 9112 §§9.3.2 and 9.6. Keep eight slots.
Every initial GET and the first 39 follow-ups include the G of the
next request. Protect that incomplete head and serve all replies
in order. Honor an announced close and require EOF. No slot can
open until at least one owner tries to send its last suffix. The
ninth client must receive a complete verified response in strictly
less than one second, including scheduling on both sides.

Apply the existing split check, without client changes, to the
native Rattle and Blood examples and the eight-slot .NET 11
comparison host from e19c5f8a. Include the [armed Blood trial](armed_move.md)
at one watch. Share CPUs 0 and 1. Use a fresh process per case.
Keep the original client and a second run with its existing trace.
Repeat in reverse order with independent builds. Preserve every
failure. This is a deadline check at one size, with no active
throughput or release ranking.

Expect that the first possible handover can already be too late
on more than one implementation. Check the time to the earliest
attempt separately from there to verified waiter. A client send
attempt precedes receipt by the server. The latter interval can
include client work and waiting for a different owner. A verified
reply need not identify which slot opened. Record client CPU,
server CPU, peak server RSS, excess sleep and verification times.

## All three can run out of time before handover

The ninth request met the deadline **13 times in 32**. All 32
completed the request checks. Each traced case verified 328
incumbent replies plus the waiter. In six of the eight traced
misses, **all eight owners** started their last suffix too late.
This happened at least once on every build. The other 11 misses
lack intermediate clocks. Keep all 19 misses.

An owner must wait for 39 replies and take 39 pauses of at least
30 ms before sending its last suffix. With 200 ms of lead that
leaves roughly **30 ms** to send the earlier suffixes, receive and
check those responses, absorb late wakeups, finish the last exchange,
make a slot available and serve the waiter. A faster final handover
alone cannot recover time spent before that last send. Earlier server
work can still change the outcome.

[First order](eight-split.jsonl.gz) and [independent reverse](eight-split-reverse.jsonl.gz).
Each row covers four launches. Waits and process CPU times are in ms.
CPU is the median across the complete client workload including setup
of the eight owners. Peak is the highest server RSS in KiB. Every
launch starts a new process. The .NET host runs under the JIT and
can still be compiling methods during a wave.

| Host | Client clocks | Under 1 s | Median wait | Worst wait | Server CPU | Client CPU | Peak |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Blood | Off | 2/4 | 1003.767 | 1172.258 | 40.897 | 76.534 | 2704 |
| Blood | On | 3/4 | 996.408 | 1096.250 | 35.294 | 74.467 | 2692 |
| Rattle | Off | 1/4 | 1040.462 | 1096.303 | 37.820 | 142.962 | 1512 |
| Rattle | On | 2/4 | 995.492 | 1060.359 | 21.022 | 69.967 | 1516 |
| C# | Off | 0/4 | 1090.497 | 1218.529 | 421.880 | 88.505 | 39672 |
| C# | On | 1/4 | 1020.548 | 1222.460 | 317.406 | 74.594 | 39560 |
| Armed Blood | Off | 2/4 | 997.253 | 1076.118 | 27.830 | 57.512 | 2736 |
| Armed Blood | On | 2/4 | 1003.081 | 1067.214 | 38.683 | 68.817 | 2728 |

For the first owner to attempt the final send, lead runs from
its first follow-up attempt to waiter start. Over 39 exchanges,
excess is time asleep beyond 1170 ms, send is time in the send
interval, and reply runs from send completion through verification.
Scheduling can affect all three. Tail runs from the first final
attempt through verified waiter reply. Columns are separate medians
in ms over four traced launches. The last column gives the [first
lost round](cutoff.md) in each case where every path ran out of
time. None of these calculations changes the gate.

| Host | Lead | Excess | Send | Reply | Tail | First lost round |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Blood | 207.954 | 9.816 | 2.758 | 14.468 | 1.942 | 8 |
| Rattle | 202.399 | 8.358 | 5.825 | 11.392 | 1.813 | 28 |
| C# | 201.434 | 9.681 | 4.265 | 24.284 | 8.125 | 21, 27 |
| Armed Blood | 202.151 | 11.450 | 4.574 | 16.173 | 1.915 | 10, 31 |

One C# wait reached 1222.460 ms. Even the smallest sum of measured
pauses less that owner's lead was 1014.241 ms. In every other trace
at least one such sum fit. That gives a necessary condition, with
no guarantee that the exchanges or handover would also fit.

## Two timely attempts that still missed

In the first C# order, the first owner finished its final send at
999.174 ms, verified the closing reply at 1007.768 ms and the waiter
finished at 1018.345 ms. In reverse Rattle, the first owner finished
sending at 999.515 ms and verified the closing reply at 999.964 ms.
Only 35,961 ns remained. The waiter finished at 1001.487 ms.

Two Rattle cases and one armed Blood case recorded **two** announced
closes at round 40. Closing clients reconnect, so arrivals after the
first announcement can also exert pressure. These traces cannot
attribute the second decision. In the first armed Blood trace the
first sender received no closing announcement at all. Keep the
[separate one-waiter check](../../../../tests/library/idle_slots.py)
and the [controlled eighth-owner checks](eighth.md).

The common limit is eight **service slots**. At this revision
[Rattle](https://github.com/davidfowl/wirelab/blob/e19c5f8ac7975a4fa766b0cce6331c048add901c/src/rattle/src/room.rs#L760-L818)
can hold an accepted socket pending a vacancy, and can also stop
accepting when every seat is waiting on input.
[Blood](https://github.com/davidfowl/wirelab/blob/e19c5f8ac7975a4fa766b0cce6331c048add901c/src/blood/room.blood#L342-L360)
removes the full listener from the poll set.
[C#](https://github.com/davidfowl/wirelab/blob/e19c5f8ac7975a4fa766b0cce6331c048add901c/src/csharp/Server.cs#L84-L112)
awaits accept in each asynchronous slot. Both native servers use
eight workers. A C# slot does not own a thread. A completed TCP
connect cannot identify acceptance, dispatch or release in these
measurements.

## Replay and limits

[Capture](eight_split.py) checks the binaries before and after.
The recorded pins alone cannot authenticate a run. [Tests](test_eight_split.py)
reject a wrong pin, moving an announced close and matching reconnect
to round 39, and a verified waiter one nanosecond before any final
attempt even when elapsed time and verdict are updated together.
[Lean](../Dispatch.lean) checks the clock partition and [Cutoff.lean](Cutoff.lean)
checks the eight paths. [TLC](Cutoff.tla) explores the smaller
two-owner, two-pause case including a mistaken single-owner cutoff,
a skipped pause and early eviction. [Vigil](../../../../spec/vigil/refill_edge.vigil)
judges the first-attempt and verified-response order and the one-second
deadline on 16 client traces. Flooring offsets to ms maps the strict
target to at most 999 ms. Raw replay checks order and the deadline in ns.

Use Blood 0.0.19, .NET SDK 11.0.101, runtime 11.0.1 with server GC
and native Rattle compiler 3237c149. No address cap. The [build](eight_build.py)
uses the complete Blood workspace, the existing eight-slot C# handover
host and repository-wide .NET settings. A first partial export omitted
the Blood workspace and a preliminary .NET build lacked server GC.
Neither was used for traffic. We replayed audited Bazel actions
(graph SHA-256 `a89a22ce254ec31506760b321425c98d2858cfd546485337ffb88baf6490db37`)
with cached component dependencies. The first native proof stopped at
the free-space guard. After clearing disposable package caches, two
fresh Rattle library and example builds including rattle_watches'
reproduction gave identical executable and verdict bytes. blood_hot
independently rebuilt both Blood hosts and C#, matched every pin and
ran reverse. admission_model reviewed the cross-language assumptions.

Use the [native environment](natural_vacancy.md#repeat), an exclusive
timing lock and a fresh output directory beside `.tools` for the local Rattle module.
The ordinary Bazel target
is shown here. Keep the matching verdict next to the executable.
Each order runs the four hosts and their mirror, first ordinary,
then traced. Reverse changes the starting order within each group.
Capture and replay both return 1 for the recorded misses. Use a
new path and `--reverse` on both commands for the second order.

```bash
m=bench.blood.current_refill.global_watch
python -B -m "$m.eight_build" "$out/apps"
git archive e19c5f8ac7975a4fa766b0cce6331c048add901c src/rattle | tar -xC "$out"
(cd "$out/src/rattle" && bazel build --lockfile_mode=error :hello)
taskset -c 0,1 python -B -m "$m.eight_split" "$out/cases.jsonl.gz" --capture "$out/apps" "$out/src/rattle/bazel-bin/hello"
python -B -m "$m.eight_split" "$out/cases.jsonl.gz"
python -B -m unittest "$m.test_eight_split" "$m.test_cutoff" "$m.test_eighth" "$m.test_eighth_model"
```
