# Can a full watch sleep through partial requests and still protect a return?

Local #303 rule and RFC 9112 §§9.3.2 and 9.6. Retain every
unfinished request, preserve reply order and announce a closing
reply when honoring a returning owner. A queued GET still needs
its verified reply in less than one second. Keep every failure.

Use the [release fix](release_move.md) as the reference. Add
[the first idle notification](armed_idle.md) directly to the same
listener, including its omission of redundant publication for partial
requests. Leave the polling intervals unchanged once a candidate
exists. Omit the other buffer and timer variants. A watch with no
local idle connection cannot evict another watch's owner. It can
omit its own pressure timer while every local request is busy, but
must still watch socket events and deadlines. A first local idle
return needs to wake this watch. The donor may be in another room.
The oldest peer's protection must survive both that notification
and the matching donor's later departure.

With eight workers and eight total slots on CPUs 0 and 1, compare
one, two and four watches. Expect less CPU during a 200 ms pause
with only partial requests. Check a first idle return, the owner
returning at 350 ms during protected handover, a silent owner,
survivor reuse and both queued deadlines. Run the original public,
handover and split checks. Check both orders of the paused,
protected and split fixtures and retain ordinary and traced results
separately. This does not change production or rank active traffic.

## Where the idle notification saves work

All six comparisons used less server CPU with the notification
during a pause with eight incomplete requests. All 12 closing
replies were announced. Both builds admitted the waiter within
406 ms and verified all seven survivors. The wait includes at
least 250 ms before the first suffix. This is an idle CPU saving.
The measurement includes all threads and cannot separate the
timer from redundant publications.

[First order](armed-move-held.jsonl) and [independent reverse](armed-move-held-reverse.jsonl)
with the same pins. Each pair shows release alone / release with
the notification. Times are ms for the isolated pause. RSS is
peak server KiB for the process. The longest requested 200 ms
pause took 212.041 ms. Keep that observation.

| Order | Watches | Server CPU | Driver CPU | RSS |
| --- | ---: | ---: | ---: | ---: |
| First | 1 | 3.969 / 0.056 | 0.071 / 0.075 | 2616 / 2708 |
| First | 2 | 6.158 / 0.039 | 0.058 / 0.115 | 2820 / 2756 |
| First | 4 | 8.217 / 0.037 | 0.055 / 0.088 | 3036 / 3020 |
| Reverse | 4 | 78.526 / 0.122 | 4.843 / 0.079 | 3048 / 3000 |
| Reverse | 2 | 7.889 / 0.044 | 0.169 / 0.072 | 2708 / 2712 |
| Reverse | 1 | 5.116 / 0.695 | 0.135 / 3.195 | 2680 / 2612 |

The [first idle check](armed-move-idle.jsonl) admitted the waiter
in 120–121 ms at every width. In the handover [first](armed-move.jsonl)
and [reverse](armed-move-reverse.jsonl) orders all 24 pairs of
queued GETs met the deadline, all 12 owners returning at 350 ms
got their announced closing reply on the same socket and all 168
survivor replies passed. Reviewer rattle_watches rebuilt and
checked the example pin from 73c2c3cc plus this generator.

Once a peer is eligible for protection the watch checks again.
Over the **whole** handover fixture CPU fell in just eight of
12 paired cases. At four watches the combined build spent more
CPU on the returning owner in both orders. Times below are ms
across six observations per row. CPU is median process time.
Wait is the longest tenth GET through verification. Lag and
exchange are maxima for the return attempt relative to its
target and from that attempt through verification. Peak is
maximum server RSS in KiB.

| Build | Owner | Server CPU | Driver CPU | Wait | Lag | Exchange | Peak |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Release | Silent | 53.404 | 7.939 | 959.834 | — | — | 3012 |
| Combined | Silent | 51.547 | 10.901 | 960.624 | — | — | 3104 |
| Release | Returns | 16.022 | 4.635 | 318.261 | 0.174 | 3.889 | 3068 |
| Combined | Returns | 11.529 | 6.370 | 341.866 | 2.033 | 1.192 | 3116 |

The six [public and handover checks](armed-move-gates.txt) passed.
With 512 total slots the store passed all [12 full](armed-move-full.jsonl)
and [eight uneven](armed-move-skew.jsonl) checks, including 512
subsequent GETs per case. With 65 waiters the worst delay was
330.780 ms. All 84 ordered pairs, three EOF checks and 384
interleaved replies passed.

## Why qualification remains open

The unchanged split test passed [7/12](armed-move-split.jsonl.gz)
and [5/12](armed-move-split-reverse.jsonl.gz) in the independent
reverse. The six untraced misses have no intermediate timestamps.
The six traced misses had at least one path with less than a
second of mandatory sleeps after accounting for the head start.
In five, all eight owners still started the last suffix too late.

The [cutoff](cutoff.md) is the first round where even zero elapsed
time on all remaining exchanges could no longer save a client
path. For example, at round 13 another 27 sleeps cost at least
810 ms. In two reverse misses every owner reached sleep 13 at
least 190 ms into the wait. Removing the entire handover after
that point would be insufficient. Earlier exchanges, client
scheduling and the initial lead all affect this result.

Times below are ms. Overrun is extra sleep on the first finisher's
39 earlier pauses. Replies cover send completion to verification
over the same exchanges, including scheduling and driver work.
Last attempt is relative to waiter start. Tail ends at verified
waiter reply and includes both clients' work.

| Order | Watches | Cutoff round | Overrun | Replies | Last attempt | Tail | Wait |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 1 | 38 | 9.852 | 18.986 | 1000.992 | 1.945 | 1002.937 |
| First | 4 | — | 6.367 | 19.307 | 999.091 | 1.759 | 1000.850 |
| Reverse | 4 | 13 | 24.954 | 61.226 | 1078.379 | 3.437 | 1081.816 |
| Reverse | 2 | 29 | 17.661 | 14.085 | 1013.728 | 3.424 | 1017.152 |
| Reverse | 2 | 13 | 20.517 | 30.386 | 1027.090 | 4.483 | 1031.573 |
| Reverse | 4 | 31 | 9.927 | 24.062 | 1008.545 | 3.509 | 1012.054 |

One four-watch case left 0.909 ms at the first final attempt
and took 1.759 ms more. Three owners attempted their last send
before one second. The first also received the only closing reply.
It completed its send at 999.411 ms and verified the closing reply
at 999.596 ms, with just **0.404 ms remaining**. The waiter verified
at 1000.850 ms, before the donor recorded its reconnect at
1001.730 ms. That reconnect timestamp includes EOF, close and a
new connection. It cannot identify when the old seat opened.
The gap from closing reply verification to waiter verification
includes both processes and cannot be charged entirely to Blood.

## How a partial request becomes a protected peer

The [generator](armed_move.py) applies `armed_idle.armed` to
the grouped room and `release_move.room` to the guarded directory.
The local count describes potential candidates. The election still
checks age, global occupancy, the oldest stamp and epoch. The first
increase following an armed snapshot requests one wake. Repeatedly
parking the same incomplete head keeps it unavailable without
rewriting its directory slot. When a donor frees its seat, the
directory retains that time only for the matching claim. The next
election must see the later movement even if the watch had already
requested a wake.

Reviewer blood_hot extracted the [native decisions](test_armed_move_native.py)
from the emitted example. Two four-seat rooms share a directory.
Both use local seat zero. Eight accepts followed by eight starts
of service wrote 16 slot stamps. Appending E to G retained GE
without another publication. Two idle returns requested one wake.
The other room's donor departed. After refill, confirmation was
possible at 975 ms idle and failed a nanosecond earlier. Seven
deliberate errors failed, including equal-length byte substitution,
missing wake and dropped release time. This fixture scripts the
clock and stubs I/O and close.

[Lean](ArmedIdle.lean) proves one wake request per armed snapshot
with growth. [The release proof](ReleaseMove.lean) checks the age
rule. [TLC](ArmedMove.tla) explored 59 distinct states with one
donor and one peer, local or remote, and a busy refill. Reviewer
admission_model checked four witnesses and four errors, including
a stale election and a delayed notification. The waiting flag is
already published and the peer remains idle. An owed wake counts
as coverage. Eventual execution and OS wake latency remain assumptions.

[Vigil](../../../../spec/vigil/refill_edge.vigil) checks an idealized
250 ms held prefix followed by a 100 ms drain. Early admission
and lost dispatch both fail. The held traces use the client's first
suffix attempt, which is a lower bound on receipt. The protected
return traces cover the second waiter and reuse. Neither projection
identifies which watch rang or proves internal event ordering.
[Replay](test_armed_move.py) separately checks the pins, deadlines
at nanosecond precision and all survivor counts.

## Repeat

Use the [release setup](release_move.md#repeat), timing lock,
and a fresh output directory on each run. Repeat held-prefix,
handover return and split captures with `--reverse` and new paths.
Both split replays exit 1. Replay the recorded held-prefix and
return rows by omitting `--capture` and the two binaries.

```bash
m=bench.blood.current_refill.global_watch
pin=a708e9fe144aad13654dfdef367ca3f6663ec1a6f36bf57a925361cf04e5114b
python -B -m "$m.release_move" "$out/release"
python -B -m "$m.armed_move" "$out/example"
python -B -m "$m.armed_move" "$out/store" --store
taskset -c 0,1 python -B -m "$m.held_prefix" "$out/held.jsonl" --armed-move --capture "$out/release" "$out/example" --trace "$out/held.trace"
taskset -c 0,1 python -B -m "$m.move_aligned" "$out/return.jsonl" --armed-move --capture "$out/release" "$out/example" --trace "$out/return.trace"
taskset -c 0,1 python -B -m "$m.first_idle" "$out/idle.jsonl" --armed-move --capture "$out/example"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --armed-move --binary "$out/example"
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
"$VIGIL" check spec/vigil/refill_edge.vigil
"$VIGIL" mutants spec/vigil/refill_edge.vigil
python -B -m unittest "$m.test_armed_move" "$m.test_armed_move_native" "$m.test_armed_move_model" "$m.test_armed_idle" "$m.test_release_move_model"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --armed-move --binary "$out/example" --split "$out/split.jsonl.gz"
```
