# What if the owner was already idle when another reply made room?

On a full eight-place Blood listener, keep the oldest eligible
peer, both checks and the last poll. [Earlier traces](../) placed
four missed attempts after a replacement but could not date
retirement. On a disposable watcher, bracket the poll and removal
without writing events between them. Keep client scheduling,
successful local writes and whole replies separate.

Compare today's rule, [the earlier guarded wait](../../watch/)
and an extension. Only if another reply made room during this
idle period, allow at least 600 ms from idle start and at least
400 ms from that move before an ordinary idle selection. The latter
is one full long pause of the existing fixed-work client. For one
move the remaining protection can never exceed 600 ms. Repeated
moves can extend it again.

Make a client wait 500 ms before handing over. Its oldest remaining
peer will attempt reuse at 850 ms from its first response. Expect
the first two rules to retire the peer early. The candidate should
cover this return without delaying the second waiter beyond the
original strict one-second deadline. Check no return, no progress,
a paused sender and a return deliberately too late. Keep every miss.

## Two returns saved, six burst failures

**Keep this change out of the shipping watcher.** It preserved the
850 ms return in both orders. Both ordinary builds still missed the
one-second deadline in a burst. At 512 places each retired 64 idle
connections for a single arrival.

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
allows idle closure. Keep [all local checks](../../../../../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
including a full listener, pending client, no request in progress,
at least 100 ms idle, oldest first and the existing limit per scan.
The [candidate](build.py) vetoes selection when the oldest eligible
peer is still protected. It never skips ahead to someone younger.
The 50 ms recheck and last poll stay in place. Each turn uses one
snapshot of the move clock. It can change between turns.

The [driver](capture.py) uses the original [ten sockets](../../gap/identity/capture.py).
After eight GETs on separate sockets, the ninth client sends half
a GET. The first owner makes room with an announced final reply.
Time a tenth client's complete GET from connection attempt to verified
receipt. Attempt a second GET on the second owner's original socket
850 ms after its first reply. Demand the announced final reply there,
then finish the half request and check all six other survivors.

| Build | First waiter ms | Reverse waiter ms | Return, first / reverse |
|---|---:|---:|---|
| Ordinary, unchanged | 190.752 | 149.973 | lost / lost |
| Trace, current rule | 247.677 | 151.130 | lost / lost |
| Trace, 600 ms from idle | 306.742 | 238.641 | lost / lost |
| Trace, also 400 ms from move | 329.036 | 325.431 | replied / replied |
| Ordinary candidate | 417.263 | 515.766 | replied / replied |

The ordinary server used 14.331 and 38.826 ms of CPU in these waves,
the driver 8.426 and 96.172 ms. Candidate server CPU was 51.793 and
118.665 ms, driver CPU 65.531 and 332.278 ms. These are whole-wave
measurements on a shared host. There is no evidence of a CPU saving.

## Which clock came first?

The [native trace](build.py) retains [accept and worker events](../build.py)
and adds the rule (`M`) and oldest eligible scan (`N`, including
the veto). Inside the table lock, take a clock before the final
readiness poll and another after vacating the slot (`R`) or deciding
to serve (`S`). Write the event after both clocks. Match slot and
accept stamp to a client port. This bounds removal from the table.
There is no clock for delivery to the peer. Instrumentation can
alter scheduling.

In the two current-rule traces removal took place 246.614–246.660
and 150.720–150.775 ms from the waiter's start. With the earlier
600 ms rule the brackets were 253.708–253.769 and 237.967–238.016 ms.
All four ended **before the requested return**. Both candidate traces
recorded a veto after 600 ms idle while the move was under 400 ms old.

Two failures look identical from the sender. Each local write
succeeded and no reply followed. The brackets distinguish them.

| Target from reply | Delay after wake | Removal ms from waiter, first / reverse | Ordering |
|---:|---:|---|---|
| 650 ms | 600 ms | 493.228–493.286 / 560.981–561.208 | After target, before actual send |
| 1,250 ms | none requested | 453.476–453.520 / 490.692–490.750 | Before target |

With no return, the waiter took 455.079 and 451.808 ms. With no
previous handover the four waits ranged from 150.787 to 156.486 ms.
A 350 ms return without the 500 ms delay succeeded on the candidate
in both orders. In the first stock trace the waiter sent 33.849 ms
**after** the return target. The wire result passed but the setup
failed the original clock check. Keep it invalid. In reverse order
stock retired the owner before its target.

An initial check put the move before receipt of the first handover.
That failed because [hand_over and leave_place](../../../../../../../src/blood/idle.blood)
both publish it. The second store can follow receipt. Check the
observed move between the partial send and the start of the ninth
client's successful accept. The older [fixed-work losses](../)
remain unexplained by these new schedules.

## Hold both admission checks

All 26 [original controls](controls.jsonl) passed on the untraced
candidate. Ten reuses and twelve waiter checks passed, the slowest
waiter taking 701.219 ms. Two sets of 2,048 verified replies had no
loss or silent EOF. Across 415 and 417 admissions, p99 was 295.75
and 315.65 ms and maximum 396.56 and 326.58 ms. The two split
workloads took 1,039.759 and 1,048.844 ms to admit a waiter. Those
test progress with active owners. The idle-owner check still
requires **less than one second**.

[Fresh bursts](bursts.jsonl) also require exactly one displaced
incumbent per arrival and a successful successor on every remaining
connection. Neither build includes the [refill experiment](../../watch/batch/).

| Places / arrivals | Ordinary / candidate worst ms | Misses each | Closed each | Reused each |
|---|---:|---:|---:|---:|
| 8 / 8 | 1,240.572 / 1,400.481 | 2 | 8 | 8 |
| 512 / 1 | 155.681 / 148.438 | 0 | 64 | 449 |
| 512 / 65 | 296.153 / 232.626 | 0 | 128 | 449 |

At 512/1 the candidate closed indices 0 through 62 and 64, leaving
63. This also fails the original closed-set check. Client creation
order cannot establish server idle order. The next comparison
needs both the refill and the timing rule, recording actual idle
stamps around the last displaced owner. The [combined trial](refill/) records those stamps.

## Check the assumptions

[Lean](Protect.lean) proves that every previously protected peer
stays protected and that a fixed move adds at most 600 ms from that
move. For a one-second bound it assumes the last move was by the
waiter's start, a positive scan by move plus 700 ms, at least 50 ms
to recheck, and strictly under 250 ms total recheck overshoot and
remaining delivery. The scheduler and repeated moves can break
those assumptions. It also proves the strict between-target-and-send
classification for any retirement in the observed bracket. Overlap
or a tie stays unresolved.

[Native extraction](boundary.py) matched Lean on 141 cases. Including
equality at 400 ms changed two answers, disabling the extension
changed nine. [Replay](replay.py) matched 134 recorded scan and order
decisions. [Tests](test_retire.py) remove a selection, alter a slot
generation, erase the veto or drop a survivor. The first replay
accepted an absent reverse file. The check now requires both orders.
A coherent rewrite of a log and hashes could escape detection.

[TLC](model.py) checked the [two scans and competing write](Delayed.tla)
in 149 states with the extension and 60 with the earlier floor.
One fixed oldest owner stays idle from tick zero, another owner
hands over at 500 ms, and a queue persists. Ticks are 50 ms, a
write is immediately visible, and finite steps are weakly fair.
The 850 ms return holds with the extension and fails on the floor.
Demanding the 1,250 ms return fails even with the extension.
Skipping the final poll violates safety. This model omits kernel
delays, multiple vacancies and repeated moves.

## Reproduce

Use Linux x86-64, Blood 0.0.19, Python 3.12, Lean 4.19 and TLC 2.19.
[First](first.jsonl) and [reverse](repeat.jsonl) used the same
executables. Reviewer `root` ran the reverse series from a separate
checkout with checked binaries. The unchanged example (`8ce80654`)
from 7af98fc2 had identical sources at 066c7cbb. The trace was
`d76e68d5`, the candidate `81a2e8ee`. A separate archive of
1a3802dd reproduced ten tests, native and model checks and all 18
failed rows including the invalid setup and six bursts. The added
eleventh test covers the missing reverse file. Combined replay
exits 1 on purpose for the recorded failures.

```bash
source env.sh
base=tests.server.admission.handover.window.first_accept
m=$base.retire
python -B -m unittest "$m.test_retire"
python -B -m "$m.boundary"
TLC_JAR="$PWD/../scratch/tla2tools.jar" python -B -m "$m.model"
python -B -m "$m.replay"
```

For a finite recapture, preserve all output even on exit 1. This
host denied network namespaces. We omitted `python tools/netns.py`
and used exclusive ephemeral loopback, client CPU 0 and server CPU 1.

```bash
out=$(mktemp -d)
python -B -m "$base.build" "$out" plain
mv "$out/plain" "$out/ordinary"
python -B -m "$m.build" "$out/trace"
python -B -m "$m.build" "$out/plain" --plain
mkdir -p ../scratch/wire
run_retire() {
    flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py python -B -u "$@"
}
run_retire -m "$m.capture" "$out" >"$out/first.jsonl"
run_retire -m "$m.capture" "$out" --reverse >"$out/repeat.jsonl"
run_retire -c '
from pathlib import Path
import sys
from tests.server.admission.handover.window.watch.batch import controls
sys.exit(controls.run(Path(sys.argv[1]), "plain"))
' "$out" >"$out/controls.jsonl"
run_retire -m "$m.bursts" "$out" >"$out/bursts.jsonl"
python -B -m "$m.replay" "$out"
```
