# Can the watcher and a worker both promise one place?

[One arrival displaced two owners](../eligibility/current/repeat.jsonl#L23)
in a disposable experiment. Its client log cannot reconstruct the
server order. Test a specific interleaving separately on the listener
from 9624ea8b. [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
permits idle closure. Under [#303](https://github.com/davidfowl/wirelab/issues/303)
one waiting GET should cost at most one existing connection in this
schedule. It must complete in under one second. Verify a new GET on
every survivor, including the original owner if it did not announce
close. The returning owner must get its complete response either way.

* Pause a returning worker after the queue and final read checks.
  If the watcher frees the longest eligible idle seat and fills it
  first, the worker should keep its connection.
* Also pause the watcher after its confirmation. If the worker
  publishes a claim first, let that reply release the seat. No
  unrelated idle connection should be retired.
* Keep an ordinary return and a no-return case. Do not extend the
  claim's 100 ms lifetime to mask a delayed claimant.

Try invalidating an observation when the table has freed any seat
since that observation began. Serialize final decisions under the table
mutex. Keep the queue probe and the worker's last receive outside it.
Do not change the watcher's idle age, two checks, final readiness
check, existing response limits or the strict one-second test.

## A full table can hide a departure

A waiter is still visible when the worker decides it can announce
close. Before it commits, the watcher can free another place and admit
that same waiter. The table looks full again. In the other order the
watcher can confirm pressure, lose the processor and resume after
the worker has already promised a place.

[The trial](build.py) counts departures once per table, with one
additional u64 and no new per-connection state. Sample before checking
the queue. Check fullness **after** the sample as well. If the worker
still finds no further input, recheck the count and fullness under the
table lock. Use a fresh clock for the existing 100 ms claim and publish
the move before unlocking. The watcher checks for a new departure,
move or live claim before selecting the oldest eligible seat under the
same lock. Its last readiness poll stays in place. The worker does no
queue probe, receive or sleep in the new critical section.

A parked [partial head](../../../src/blood/idle.blood#L40-L49) or
[unsent reply](../../../src/blood/idle.blood#L220-L231) has the
all-ones idle start. [The visit](../../../src/blood/shutdown.blood#L234-L255)
copies that value back. The refill variant also explicitly excludes
uploads and closing seats in both counting and selection. The table
count assumes no wrap and that each retirement passes through
`vacate`. Waiting to enter the lock no longer consumes claim time.
Preemption after the fresh clock sample can still consume it.
The expiry rule itself is unchanged.

### Why refill matters

The first guard (named `safe` in the data) rejected even the watcher's
**own** previous retirement. With 512 places and 65 arrivals, 58 replies
missed the deadline. At the final check 503 old sockets had closed.
That count includes any ordinary timeouts during the long wait.
It cannot be attributed entirely to deliberate retirements.

The second variant (`refill`) combines the guard with the
[paired watcher](../../../tests/server/admission/handover/window/first_accept/retire/refill/qualification/wakeup/pair/).
For each successful retirement, accept one waiter before checking the
queue again. The next comparison credits exactly the departures this
watch has already filled. A different departure still forces a fresh
scan. Keep the age and move protection, the 50 ms confirmation, the
100 ms spacing and the per-turn limit. This uses the paired schedule
before [the earlier first look](../eligibility/). The combination changes
more than the guard, so its latency difference cannot isolate the cost
of the new lock or count.

[nginx drains a bounded batch](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_connection.c#L1405-L1442).
We keep the oldest-first preference but require new demand before
sacrificing another connection. See [the policy and test comparison](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot).
No nginx test or benchmark was run here.

## What the sockets showed

Use [9624ea8b](https://github.com/davidfowl/wirelab/commit/9624ea8b)
for the instrumented trials. Settle the startup connection, fill the
listener, then refresh each owner. Send a waiting GET and have owner
zero return 120 ms after its previous reply. Check its whole response
before reading the waiter's. Record the waiter's verification deadline
from before connect. The client reads serially, so a delayed owner
can delay verification even after the waiter has been accepted.

* **Worker paused.** In [the first comparison](trace.jsonl#L1-L2)
  the worker saw demand around 103 ms. The watcher refilled seat one
  by 211 ms. At 454 ms the worker still committed to close seat zero.
  With the guard, seat one was filled by 214 ms and the old observation
  was refused at 455 ms. All eight survivors answered again.
* **Watcher paused too.** The [nine-seat run](trace.jsonl#L3-L4)
  pauses the worker 165 ms and the watcher 300 ms. The original
  watcher closed seat one even after the worker promised seat zero.
  The guarded watcher let seat zero serve the waiter. The claim had
  expired by the time the watcher resumed. The move stamp survives.
  [TLC](MODEL.md) isolates why its comparison matters. The trace
  cannot say which individual check vetoed a retirement.
* **Controls.** A ten-seat return has no injected pause. The last
  eight-seat case has no returning owner. Both kept every expected
  survivor. [The initial four probes](probe.jsonl) and the
  [independent reverse](trace-reverse.jsonl) retain both original
  failures each. The [refill run](refill-trace.jsonl) and its
  [independent repeat](refill-trace-reverse.jsonl) handled both orders.
  Reversing a single build leaves the four cases in the same order.

The trace joins the client's local port to `A` (accept) and the
seat and accepted timestamp to `W` (worker) and `R` (retirement).
`N` records the first notice, `T` the turn, confirmation and resumption.
`C` bounds the worker's final decision and records its move sample
and result. Its move value on stock is the earlier clock used in
the claim, not the time of publication. `L` is sampled after the
seat-zero occupancy decrement, before any clearing of its claim.
It identifies a place only. A second late marker after 300 ms of
settlement on a reused seat is consistent with client cleanup.
It cannot replace the required original marker. Trace output, including
a retirement record under the lock, changes timing. The injected pauses
are controls. No natural frequency or explanation of §621 follows.

### Uninstrumented listener

Worst per-client milliseconds, number of old connections closed
and number of follow-up GETs verified. Raw [stock](stock-first.jsonl),
[guard](safe-first.jsonl) and [refill](refill-first.jsonl) at 9624ea8b.

| Places / waiting | Stock | Guard | Guard with refill |
|---|---:|---:|---:|
| 8 / 8 | 1112 / 8 / 8 | 1116 / 8 / 8 | 826 / 8 / 8 |
| 512 / 1 | 151 / 64 / 449 | 152 / 1 / 512 | 54 / 1 / 512 |
| 512 / 65 | 272 / 128 / 449 | 9209 / 503 / 74 | 148 / 65 / 512 |

At 512/65, stock, guard and refill used 8.08, 135.70 and 14.57 ms of
server CPU through burst verification. Client CPU over the whole trial,
including setup and reuse, was 501, 493 and 444 ms. Settled PSS was
2111, 2119 and 2178 KiB. Peak RSS was 2728, 2736 and 2836 KiB. The
[reverse](refill-reverse.jsonl) cost 13.96 ms server and 800 ms client
CPU with a 170 ms worst reply. A shared host and varying schedules
limit comparison. No allocation counts, sustained load or CPU win.

Stock also retired four for three arrivals with 16 places, including
split and silent cases. Both stock and the first guard lost the delayed
reuse in the shift case. Stock originally selected a historical trace
path because its name was reserved. Keep the nine completed rows and
the [separate shifted run](stock-shift.jsonl). The driver now disables
that selector for uninstrumented programs.

The refill version passed ten cases in both orders and [26 controls](refill-controls.jsonl).
After [shared sessions](https://github.com/davidfowl/wirelab/commit/83ef9cd4)
we rebuilt it. The [forward](session/refill-first.jsonl) and
[reverse](session/refill-reverse.jsonl) took 756 and 762 ms at 8/8,
144 and 186 ms at 512/65. Both checked every successor. The
[26 repeated controls](session/refill-controls.jsonl) passed. The
two cost runs lost no requests and verified admissions within 408 ms.

In [24 recently refreshed cases](session/recent.jsonl) at 83ef9cd4
we repeated the same phases and both orders from §621 on uninstrumented
stock and refill. All returning owners got their expected replies and
all closed sets and successor checks matched. With eight arrivals all
four stock bursts missed (1219–1274 ms), while the four refill bursts
finished in 854–929 ms. Median server CPU rose from 9.46 to 11.06 ms
per eight-client burst. Client CPU to verification went from 3.72 to
4.04 ms and final PSS from 1929 to 1943 KiB. These timings include
client scheduling. We have no accept or kernel clocks on those rows.

**Decision.** Advance the combined candidate to integration review.
Keep it out of the live server for now. The bounds above do not
discharge the [earlier delayed-turn misses](../eligibility/delay.jsonl)
or establish progress on a long stream. Next carry the guard into
the public adapters, check the previous pressure and parked-body
schedules, migrate the old source controls with their preimages
pinned and rerun the complete native server suite with #270 and #297
coordination. Leave #303 open.

## Reproduction

Use Linux x86-64, Blood 0.0.19 (5e13f0cd), Python 3.12.14 and Lean
4.19.0. Set TLC_JAR to the repository pin. This host denied network
namespace creation. All measurements used a common timing lock with
exclusive loopback, server on CPU 1 and client on CPU 0. Run from the
repository root. Preserve nonzero statuses and rows before continuing.

```sh
source env.sh
k=bench.blood.return_seat
d=$(mktemp -d)
for name in stock safe refill stock_trace safe_trace refill_trace; do
  python -B -m "$k.build" "$d" "$name"
done
for name in stock refill; do
  python -B -m "$k.build" "$d/session" "$name" --session
done
for mode in trace trace-reverse plain plain-reverse refill-plain refill-trace refill-trace-reverse; do
  taskset -c 0,1 python -B -m "$k.capture" "$d" "$mode" > "$d/$mode.jsonl"
done
for name in stock safe; do
  taskset -c 0,1 python -B -m "$k.qualify" "$d" "$name" first > "$d/$name-first.jsonl"
done
for dir in "$d" "$d/session"; do
  for mode in first reverse controls; do
    taskset -c 0,1 python -B -m "$k.qualify" "$dir" refill "$mode" > "$dir/refill-$mode.jsonl"
  done
done
taskset -c 0,1 python -B -m "$k.recent" "$d/session" > "$d/session/recent.jsonl"
python -B -m "$k.decision"
python -B -m "$k.model"
python -B -m unittest "$k.test_replay"
python -B -m "$k.replay"  # exits 1 on the preserved failures
```

The replay above checks the committed captures, including the first
stock-only subset of the trace schedule and the interrupted stock
series. It verifies binary pins. Fresh schedules can differ. The
native command wrapper returned 1 even on an explicit successful
shell exit. We report the individual measurements. The independent
reviewer reproduced successful exits for both reversed qualification
runs and the repeated refill trace, and replayed the uninstrumented
client rows through the capture driver. The original six forced
double closures and the failed qualification rows still fail replay.
There are 184 rows in all, with 20 failures. Reviewer blood_progress
ran independent reverse captures and challenged the clock and cleanup
checks. handoff_model checked both decision orders and claim expiry.
From a separate archive of ad5e1e96, blood_progress matched all
18 result files byte for byte, passed the 12 regression tests and
reproduced the 20 failed rows and the reported recent-burst metrics.
All eight native executables matched their pinned hashes, and all 144
Blood sources per build matched regeneration. The incoming standard
session control at 83ef9cd4 checked both fixed and chunked messages
on the unmodified Blood fixture and example. This work did not run
the complete cross-language gate or a sustained workload.

[Lean and TLC](MODEL.md) check the decision under stated assumptions.
The native helper agreed with Lean on 36 cases. Ignoring departures
changed eleven and ignoring fullness changed seven. The additional
Lean lemma counts the watcher's own completed refills, assuming each
corresponds to one retirement and no overflow. There is no claim that
the compiled loop always maintains that correspondence. The bounded
model handles one waiter. It does not cover a whole 65-client burst.
