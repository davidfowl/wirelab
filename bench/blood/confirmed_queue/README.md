[Previous schedule](../announced_turn/) / [Issue #303](https://github.com/davidfowl/wirelab/issues/303)

# Can the eighth client get a reply and keep its place?

**Yes in the main experiment. Keep the release gate open.** A disposable
Blood listener answered all 288 initial GETs under one second and served
all 288 second GETs. When clients read EOF but kept their own ends open,
the same listener missed 12 of 48 initial deadlines. No change shipped.

## Which change helped?

Eight owners refresh their connections before eight newcomers connect.
Between zero and eight owners then attempt another GET, starting at
120 ms and spaced 12 ms apart. A returning owner can free a place with
an announced final response. The watcher makes room for remaining
waiters. We check **under 1,000 ms** from each pre-connect timestamp
through verification of the full reply, all expected announcements
and reuse after settling. These are local goals. [RFC 9112 §9.5 and
the retirement rules](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
permit closing an idle connection. A missing announcement here means
the proposed handover schedule did not complete.

Each row covers both orders, both phases and all nine return counts.
CPU is median server / client process time in ms per burst. PSS is the
median server sample in KiB before admissions and after settling. CPU
excludes startup, warmup and the reuse check.

| Native example | Late / 288 | Worst ms | Bursts failing reuse / 36 | CPU ms | PSS KiB |
|---|---:|---:|---:|---:|---:|
| Previous timer | 24 | 1,252.32 | 0 | 5.18 / 5.40 | 1,899 / 1,966.5 |
| Earlier confirmation | 0 | 984.99 | 1 | 4.44 / 4.77 | 1,897.5 / 1,951 |
| Plus reuse guard | 0 | 953.54 | 1 | 5.39 / 4.88 | 1,895 / 1,967 |
| Plus fresh demand check | 0 | 972.41 | 0 | 5.46 / 5.73 | 1,891.5 / 1,946.5 |

1. [First](first.jsonl) and [reverse](reverse.jsonl) interleave the
   previous timer and a shorter path. After a confirmed retirement,
   successful refill and continued pressure on a previously protected
   group, sample demand immediately. Wait another 50 ms to confirm.
   Keep both checks, the final socket test and the per-scan ceiling.
   The previous timer required 100 ms between decisions.
2. [Guard](guard.jsonl) and [reverse](guard-reverse.jsonl) restore the
   [400 ms reply protection](../reuse_clock/) and allow a fresh scan
   after refilling a place used for a request. Both 300 ms client pause
   [controls](paused.jsonl.gz) passed. Without that protection the pause
   at wake lost a GET and the pause between turns produced two EOF notices.
3. [Rearm](rearm.jsonl) and [reverse](rearm-reverse.jsonl) also reset the
   worker probe timestamp when a claimant releases its place. Another
   worker can check the queue after refill even within the same millisecond.
   The claim, full-table and departure checks still apply. Both
   [pause controls](rearm-paused.jsonl.gz) passed.

The latter two builds ran separately. The CPU and memory differences
include host variation. These measurements do not establish a speedup.
All four builds passed [zero and one waiter at 24 places, crowded reuse,
a full listener and pipelining](controls.py). The concentrated burst
exposed outcomes those tests missed.

## Why check the second GET?

In reverse order, owner five ran 15 ms late and owner six followed it by
less than a millisecond. Only seven owners announced closure. All eight
newcomers received an initial reply. The first second GET encountered
EOF, so the original driver stopped before checking the other seven.
[Four repeats](repeat.jsonl) saw one missed announcement but no failed
second GET. With the guard, a separate run missed two announcements and
also failed on the first reuse.

[The focused workload](compressed.py) delays owner five by 15 ms while
retaining all other targets. It checks every newcomer and any original
without an announcement. With clients closing after EOF, the [first
block](close.jsonl) and [independent repeat](review.jsonl) saw failures
in **5 of 8** delayed cases with the guard. Owner six stayed usable while
the first newcomer had closed. With the fresh demand check **8 of 8**
delayed cases passed. Both builds passed all four undelayed cases each.
Client intervals alone cannot tell which server probes shared a clock tick.

**Keep the [first block with the client write side open](hold.jsonl).**
This driver originally waited until teardown to close after reading EOF.
That differs from the queue driver. We repeated with prompt close and
kept both behaviors. With the write side open only one original announced
closure per burst. Across both builds 26 of 96 admissions missed one
second. Every newcomer remained reusable. The focused workload verifies
first replies after all owner attempts. Its times include client scheduling.
The hold and close files come from separate invocations. The row format
does not timestamp the client close itself.

## What Lean establishes

For k announced departures, 1 ≤ k ≤ 7, the [previous bound](../announced_turn/)
left too little time for one to three returns. [Refill.lean](Refill.lean)
checks a sufficient budget for the new path. Count excess time over
650 ms before the first decision, over 50 ms between successive decisions
and all time from the final decision to the last verification. Measured
from the earliest connect, the completion bound in milliseconds is

    650 + (7 − k) × 50 + total excess

Strictly less than 50 × k ms excess suffices. At equality a model
schedule can miss. [Replay](replay.py) matches the idle stamp, birth,
slot, departure count, readiness interval, replacement and first worker
visit in the [14 guarded traces](trace.jsonl). All satisfied the bound.
With one departure the two observed excesses were 3.10 and 3.35 ms.
The proof assumes these time budgets. It cannot predict scheduling or
establish the compiler and network behavior. These traces cover the guard
before rearming and exclude both endpoint counts.

## Repeat

Linux x86-64, Python 3.12.14, Blood 0.0.19 (5e13f0cd), Clang and LLD 19,
Lean 4.19.0, checkout with history. [Build](build.py) uses the same
disposable source at 9eb7bbdd as the previous timer. Check and lint ran
with unused-effect advice. Keep failed captures and run every order.
The offline tests check the recorded failures. Replay exits 1 with 34
failed cases, including the controls. Fresh schedules can differ.

```bash
source env.sh
m=bench.blood.confirmed_queue
python -B -m unittest "$m.test_replay"
python -B -m "$m.replay"    # expected exit 1
out=$(mktemp -d)
python -B -m "$m.build" "$out/bin"
set -o pipefail
run_queue() { python tools/netns.py taskset -c 0,1 python -B -m "$m.$1" "${@:2}"; }
for order in first reverse repeat guard guard-reverse trace rearm rearm-reverse; do
  run_queue capture "$out/bin" "$order" > "$out/$order.jsonl" || echo "Review $order"
done
for arm in ordered confirmed reuse rearm; do
  run_queue controls capture "$out/bin/$arm/blood" > "$out/$arm-controls.jsonl"
done
run_queue paused "$out/bin" | gzip -n > "$out/paused.jsonl.gz"
run_queue paused "$out/bin" rearm | gzip -n > "$out/rearm-paused.jsonl.gz"
for mode in hold close; do
  run_queue compressed "$out/bin" "$mode" > "$out/$mode.jsonl" || echo "Review $mode"
done
python -B -m "$m.build" "$out/review"
run_queue compressed "$out/review" close > "$out/review.jsonl"
python -B -m "$m.replay" "$out"
```

Here the host denied namespaces. Agents serialized loopback runs with
an exclusive lock. Admission clients used CPU 0 and listeners CPU 1.
Handover and pause controls allowed both CPUs. The independent repeat
rebuilt the rearmed executable and checked the guard binary by hash.
The five builds also reproduced byte for byte in a separate build.

Next, separate the time to release a draining connection from the time
to select an idle peer. Keep the existing drain policy, reuse checks and
one-second deadline. Full native integration and qualification remain open.
