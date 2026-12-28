# Does a watchdog need the watch it saw?

The [local pop](local_pop.md) leaves the watch visible, but TLC
found that a watchdog using an earlier stamp can still take a
fresh publication. The staged trace cannot say who took it. Test
that interpretation before drawing a conclusion about scheduling.

Local rule for the disposable four-watch store. After observing a
nonzero stamp at least one millisecond old, the watchdog may take the
watch only if the same stamp is still present under the aside lock.
On mismatch leave both stamp and watch untouched, and let guard_open
recheck as usual. Keep the offer path, watchdog interval, current
owner wake, helper limits and shared admission rules. Preserve
RFC 9112 §9.3.2 reply order. The check concerns observed time, not
publication identity. Equal timestamps remain indistinguishable.

Compare against the prior unconditional take in a native two-guest
fixture, including a stale observation followed by a valid retry.
In one staged check per marked variant, classify the most recent
successful whole-watch transfer at an absent first helper pop, under
the same lock. A donor taking a watch with an empty ready list may
already have drained the batch. Do not count this as evidence of
inaccessible ready work. Keep failures and the prior witness criterion.

## What the runs showed

**Seven first attempts saw an absent watch. All seven followed a
local transfer with zero guests ready.** None pointed to a watchdog
take. Keep both [original](prior-stamp.json) and [conditional](stamp-marks.json)
captures. Each verified 576 replies on 192 connections. The original
recorded 18 helper visits including two from successors. The new
build recorded eight, none from successors, so its witness returns 1.
Peak helper overlap was one in each run. The independent reviewer
admission_model rebuilt the same unmarked binary and confirmed the
two witnesses and both admission files by offline replay.

The [diagnostic](guard_stamp.py) writes a transfer tag under the
aside lock and reads it under that same lock only for attribution
on an absent watch. A failed first pop reports 0 for an empty watch,
129 for no known transfer, 130 for other takers, 131 or 132 for a
current or stale watchdog take, or 133 plus ready depth at local
transfer. [Replay](guard_marks.py) checks the tags, then projects
them onto the [original receipt check](receipts.md). Tags describe
the most recent transfer. They cannot identify the exact queue
contents at a later miss or attach that transfer to a particular
hint. First attempts cover setup and reuse too. Only complete visits
are filtered by the staged interval. Trace writes perturb scheduling.

The records give no reason to attribute a speed problem to stale
watchdog takes. A helper might arrive after a local drain. The next
question is how much of a batch is still available at the first
successful pop and how early the worker gets a chance to help.
Do not ship a watchdog change on this evidence.

## Admission

The watchdog change applies to all widths. Only four watches use
the local pop and routed helpers. [Full](stamp-full.jsonl) passed
12/12 and [uneven](stamp-skew.jsonl) 8/8, including reuse of 512
connections in each case. All 84 ordered pairs, three EOF checks and
384 interleaved replies passed. For 65 waiting clients, the three
latency columns are independent maxima in ms, with client scheduling
and checking included. The driver sends the batch before reading.
Server CPU covers arrivals through verification. This check has no
target dispatch clock. It does not qualify split timing or speed.

| Watches | Connect through send | Send to checked reply | Whole exchange | Server CPU ms | PSS KiB before / after |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1.088 | 327.162 | 327.204 | 11.564 | 2366 / 2522 |
| 2 | 0.235 | 303.974 | 303.993 | 13.702 | 2626 / 2650 |
| 4 | 1.874 | 265.268 | 265.286 | 18.561 | 2598 / 2598 |

## Boundaries

[Lean](GuardStamp.lean) proves that a matching publication remains
due at transfer given a monotone clock. Assume no arithmetic wrap.
The [native fixture](test_guard_stamp.py) compares 36 vectors, using
the compiler's age expression and actual latch operation. It tests
the time gate and the conditional take separately. After a quick
refresh a stale observation fails, the helper consumes the next guest
and a new due observation succeeds. Unconditional transfer, a strict
time boundary and clearing the stamp on refusal all fail controls.

[TLC](GuardStamp.tla) explored 324 distinct states for a local worker
and one watchdog with one retry, 1–3 ticks of one millisecond and
sequentially consistent atomic stamps. It preserves the alternative
offer CAS outside the mutex. It found a successful same-tick
republication, valid later retry and refusals following both kinds
of refresh. [Five mutations](test_guard_stamp_model.py) failed,
including a CAS outside the mutex. [Vigil](../../../../vigil/models/refill_news.vigil)
checks a refresh racing the watchdog with no worker free to offer
to. Both unconditional transfer and erasing a fresh stamp fail.
No judged marks, fairness, wake delivery or shutdown claim.

## Repeat

Use [the native setup](relay.md#repeat) and fresh destinations.
Run the two witnesses separately to preserve a missed successor.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
pin=f9169ecbd5886a144de68d6b6934ea600598758f25fb4f115737adb4ffb35e30
python -B -m "$m.guard_stamp" "$out/guarded-stamp"
python -B -m "$m.guard_stamp" "$out/prior-stamp" --prior --marked
python -B -m "$m.guard_stamp" "$out/stamp-marks" --marked
python -B -m unittest "$m.test_guard_stamp" "$m.test_guard_stamp_model" "$m.test_receipts"
vigil/bin/vigil check vigil/models/refill_news.vigil
vigil/bin/vigil mutants vigil/models/refill_news.vigil
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/guarded-stamp"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/guarded-stamp" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.guard_marks" "$out/prior.json" --prior --capture "$out/prior-stamp"
taskset -c 0,1 python -B -m "$m.guard_marks" "$out/current.json" --capture "$out/stamp-marks"
python -B -m "$m.guard_marks" "$d/prior-stamp.json" --prior
python -B -m "$m.guard_marks" "$d/stamp-marks.json"
```

## Independent check

At 43003bb6 admission_model reproduced all five guard tests in a
separate archive. A local worker can sample a stamp, pause inside the
mutex and publish that sampled value after an outside offer CAS
advanced the stamp. This is another reason not to infer monotone
publication or a unique generation from a clock. The model abstracts
worker availability. No evidence of this interleaving on the live
four-watch adapter.
