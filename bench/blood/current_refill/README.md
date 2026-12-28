# Can a fresh queue check protect a returning Blood client?

## Expected before measurement

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
allows an idle connection to close. The [local policy](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
requires a full listener and a waiting connection. In #303 one
stable waiter should displace only one eligible owner, even at 24
places where a turn can spend three. With zero waiters keep everyone.
With two admit both. Verify another GET on every survivor and newcomer.
Require each reply in strictly less than one second from connect.

Compare the shipping listener at e97c1911, a disposable port of the
[guarded refill](https://github.com/davidfowl/wirelab/commit/79bc6b98)
and that port without the in-loop queue check. Expect 3, 1 and 2
retirements for a single arrival at 24 places. An unsuccessful accept
should leave an empty seat and stop the last arm. At eight places
all three should agree. Keep the new served-request decision, final
read, announcement, 100 ms claim and 50 ms second check.

Check the ordinary crowded, full and paired phases separately. Preserve
every original verdict. A fast newcomer cannot compensate for a lost
reused request. Check a returning owner against the arrival too.
A passing count alone cannot identify which client was displaced.

## What changed for the client?

One new client took three places on the shipping build. Checking
the queue once per retirement saved two existing connections. With
the same first check but no in-loop check, the listener closed a
second owner before an unsuccessful accept stopped it.

| 24 places, one arrival | Owners closed | Verified follow-up GETs |
| --- | ---: | ---: |
| Shipping | 3 | 22 |
| Guarded refill | 1 | 24 |
| Refill without the last check | 2 | 23 |

Both [forward](forward.jsonl) and [reverse](reverse.jsonl) runs
produced those results. At eight places all three closed one.
Across 8, 16 and 24 places with zero, one and two arrivals the
candidate passed 18/18. Stock displaced eight extra owners across
both orders, the omission six. The existing general socket check
accepted all 54 rows. The stricter displacement check rejected
both series. [Replay](replay.py) requires those failures.

Each cell below covers nine bursts in one order. CPU sums use
process clocks from immediately before the first connect through
response verification, excluding survivor checks. Peak is the
largest listener high-water mark. The client runs on CPU 0 and
listener on 1. These are short samples on a shared host.

| Build and order | Slowest admission ms | Server CPU ms | Client CPU ms | Peak KiB |
| --- | ---: | ---: | ---: | ---: |
| Stock forward | 301.25 | 3.93 | 5.27 | 2600 |
| Refill forward | 301.18 | 3.48 | 7.14 | 2632 |
| Omission forward | 301.33 | 4.11 | 5.33 | 2584 |
| Stock reverse | 200.73 | 3.75 | 4.71 | 2584 |
| Refill reverse | 295.01 | 3.26 | 5.91 | 2572 |
| Omission reverse | 298.62 | 3.56 | 5.35 | 2588 |

In eight separate owner returns, the oldest client woke 0.11–0.84 ms
after its scheduled 120 ms return. Each got its reply announcing
closure. The waiting GET finished within 212 ms. The two ordinary
builds also passed crowded, full and paired in both orders on shared
CPUs 0 and 1. No fresh or reused request failed, no EOF was noticed
before sending and no pair was cut. Slowest reported admission was
345.90 ms. These short phases never exercised the 100-request share.

The [always-early check](../../../tests/library/idle_slots.py) did.
All three builds announced the first close at 100. The newcomer
finished 101–108 ms **after the first owner reached its share**.
This workload measures a different interval from connect-to-reply.
[Two separate 512-place runs](boundary.jsonl) on refill admitted
eight and 65 arrivals within 79.30 and 328.93 ms respectively.
Each verified 512 follow-up GETs and the original prefix check.
Keep the [previous setup, order and busy reuse failures](https://github.com/davidfowl/wirelab/tree/4b39adf8/bench/blood/one_waiter/listener).
Client reply order can [differ from server idle order](https://github.com/davidfowl/wirelab/tree/8f859e7e/bench/blood/one_waiter/listener/order).
These trials cannot explain those failures. No listener change ships here.

## What is connected?

[Build](build.py) applies the [watch change](watch.patch) and the
[worker decision](../return_seat/build.py) in an archive only. At
e97c1911 the worker still checks for buffered bytes and does a final
read before its share runs out. Only the second queue probe inside
the turn differs between refill and the omission. The change belongs
to Blood's room table and worker claim. C# and native Rattle have
separate admission paths and remain outside this comparison.

* [Lean](../one_waiter/Turn.lean) proves the one-turn count under
  stable demand, no competing departure, successful available accepts
  and an empty place after a failed accept. Replay compares all nine
  projections with each build in each order.
* [Vigil](../../../vigil/models/refill.vigil) checks one confirmed
  turn, one waiter, all owners quiet, one watch, no delays, at eight
  and 24 places. Both mutants fail only at 24. The 12 judged traces
  use client observations of closed sockets after settling. These
  connect the count alone. No retirement instant, internal queue state
  or identity follows from it.
* TLC explored [68 states](../return_seat/Seat.tla) for the worker
  race and [146](../../../tests/server/admission/handover/window/watch/batch/departures/Admission.tla)
  for four slots with a limit of three. The negative controls still
  give witnesses. Assume distinct move stamps and no counter wrap.
  The native claim predicate check covers 36 cases. Neither model
  verifies the compiled loop, socket stability or real-time fairness.
* Reviewer `refill_check` independently rebuilt [f92a73c3](https://github.com/davidfowl/wirelab/commit/f92a73c3).
  All hashes matched. Of 161 Blood inputs only room and idle changed.
  Reverse 24/1 and 8/1, Lean, both ordinary handovers and all three
  always-early checks reproduced. The 512-place runs and scheduled
  returns remain single-operator observations.

## Reproduce

Linux x86-64, Blood 0.0.19 (5e13f0cd), Lean 4.19.0, pinned TLC_JAR,
Git history including e97c1911. Build first. Use tools/netns.py for
listeners or coordinate exclusive ports if namespace creation fails,
as it did here. The capture commands return 1 on any missed target,
including the expected excess closures. Inspect both files with
replay. Hashes are pinned to the recorded toolchain.

```sh
source env.sh
m=bench.blood.current_refill
out=$(mktemp -d)
python -B -m "$m.build" "$out/blood"
for order in forward reverse; do
  taskset -c 0,1 python -B -m "$m.capture" "$out/blood" "$order" > "$out/$order.jsonl"
done
taskset -c 0,1 python -B -m "$m.boundary" "$out/blood" > "$out/boundary.jsonl"
python -B -m unittest "$m.test_replay" bench.blood.one_waiter.test_replay
python -B -m bench.blood.return_seat.model
python -B -m bench.blood.return_seat.decision
python -B -m tests.server.admission.handover.window.watch.batch.departures.model
bash scripts/ci/vigil.sh
vigil/bin/vigil mutants vigil/models/refill.vigil
# Omit "$out" to check the committed recordings.
python -B -m "$m.replay" "$out" > "$out/refill.trace"
vigil/bin/vigil judge vigil/models/refill.vigil "$out/refill.trace" --unit ns
```

## Follow-up expectation for the second waiter

After an owner announces a close, the next queued connection can
displace another owner before its scheduled 350 ms return. Repeat the
[ordinary return](../../../tests/server/admission/handover/window/watch/batch/qualification/parked/trace)
and preserve all failures. Add the existing 600 ms lower bound on
the idle age of the oldest peer if a handover occurred during its
idle interval. Apply it at each scan and at commitment. Do not skip
the oldest. Preserve the existing patience check. Without a move,
the extra bound must have no effect. Expect the return to succeed
and the tenth reply within one second. Test a quiet peer as well.
The one-second variant should miss the latter deadline. A scheduled
950 ms attempt and a 350 ms wake held for 600 ms can both miss reuse.
