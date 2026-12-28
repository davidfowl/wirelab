# Can a busy room leave enough queue space for the other three?

[Four shared places](shared_guest.md) kept one stalled helper from
holding three other connections. One donor still took the entire
queue in the reverse order. Use the same 16 queued guests as the
[private packets](four_guests.md), four helpers, four donors and
512 slots. Keep the single-guest handoff and the original refusals.

Local #303 rule under RFC 9112 §9.3.2. Each donor can reserve at
most four entries, including any sends in flight. The donor still
owns a guest until a successful send. On exhausted allowance restore
the guest immediately and stop offering. On channel refusal return
the permit as well. A delivered guest carries its room's permit.
Release it exactly once before service or during final drain. This
must leave room in an open channel for every admitted reservation
even if the other rooms fill their allowances. No guarantee about
runtime scheduling or a particular visit's completion time.

Check all queue occupancies and hold a first visit open while a
second worker serves the following three. Force full and closed
channel refusals, stalled receivers and drain. Compare the same
shared-channel socket witness before and after in both orders.
Keep the existing overlap requirement, verified response checks
and every failure. Neither the public listener nor its thresholds
change.

## Does the queue size explain the difference?

Hold all receivers back. Present 32 ready guests to room zero,
then eight to each other room. Keep a 16-place channel and the
same offer loop. With 16 permits for each room, the distribution is
**16, 0, 0, 0**. With four permits each, the
distribution is **4, 4, 4, 4**. The [native fixture](test_room_credit.py)
requires the first build to fail the equal-allocation assertion and
then confirms its actual distribution. This isolates reservation
from channel size under that schedule. A donor cannot use another
room's unused allowance, even when it is the only busy room.

The [generated code](room_credit.py) shares one group of four Blood
semaphores across the listener. Each queued transfer identifies
its room. A receiver releases that room's permit before entering
the application. A failed send releases it before restoring the guest
to a private stack. The final drain releases before disposal.

The native test feeds all 625 combinations of 0–4 already queued
guests in each room through the same fan. Fill every room to its limit,
attempt another send, verify the remaining stacks, drain and check
that each semaphore again has exactly four permits. Short synthetic
stacks set the starting occupancies. A one-place channel forces
a full error and a closed channel forces the other failure. The
[earlier stall test](shared_guest.md) still finishes three visits
while the first is blocked, now with all four permits available
during the stall. A 15-place queue or omitting the return on refusal,
drain or receipt fails the corresponding check.

## Do other rooms actually get work to helpers?

Both orders reached the existing two-helper overlap requirement on
both builds. Each verified 576 responses. The independent build by
`rattle_watches` matched 10a0ac78 from c7043f58 plus the new adapter.
Each row shows the number of visits on helpers from each room, peak
overlapping visits for one publication and time with visits in at
least two rooms. See [forward](credit-dispatch.jsonl) and
[reverse](credit-dispatch-reverse.jsonl).

| Order | Queue | Visits by room | Peak | Across rooms µs |
| --- | --- | --- | ---: | ---: |
| First | Four shared places | 5, 4, 4, 0 | 3 | 0 |
| First | Four permits per room | 5, 5, 4, 5 | 3 | 25.589 |
| Reverse | Four permits per room | 4, 5, 5, 4 | 2 | 0 |
| Reverse | Four shared places | 4, 2, 0, 0 | 2 | 19.789 |

Each room hit its allowance once in both orders. No reserved send
was refused. Five transfers are possible because permits return as
work starts. [Replay](credit_marks.py) checks the marks and original
seat, interval and worker rules. It does not sample permit counts.
The new socket arm changes both queue size and reservation. Staging
through verification varied from 5.264 to 65.213 ms in reverse. Visits
can include descheduling, and no donor times were measured. This is
evidence of access to helpers, with no throughput or fairness claim.

## Do the existing admission checks still pass?

All [12 full](credit-full.jsonl) and [eight uneven](credit-skew.jsonl)
cases passed with the expected oldest departures, no premature
retirement and 512 verified reuses per launch. The 84 ordered pairs,
three EOF checks and 384 interleaved replies also passed. Only the
four-watch case uses the new handoff. These idle cases leave the
[protected request deadline](header_memo.md) unresolved.

At 65 arrivals on two CPUs, last start is relative to the start of
the client loop. The three maximum intervals are measured separately
in ms. Scheduling can affect all three. Server CPU spans the arrival
and verification loop. Peak RSS includes startup.

| Watches | Last start | Max open and send | Max reply | Max wait | Server CPU ms | Peak KiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 7.895 | 2.095 | 378.177 | 378.215 | 21.360 | 3156 |
| 2 | 4.243 | 0.421 | 293.470 | 293.489 | 15.205 | 3296 |
| 4 | 3.192 | 0.260 | 319.019 | 319.036 | 15.235 | 3276 |

One observation per cell. The earlier four-watch wait was 280.695 ms.
Do not infer a latency improvement. Keep the build experimental.

## What is guaranteed?

- [Lean](RoomCredit.lean) partitions each room's four permits among
  free, sender-held, queued and received pending release. Under those
  transitions every pending sender has space. Sixteen places are
  necessary for the last sender with 15 already queued. This assumes
  no other producers. A closed channel can still refuse.
- [TLC](RoomCredit.tla) explored 664 states with two rooms, one permit
  per room, one receiver and a drain after join. The [controls](test_room_credit_model.py)
  catch undersizing, unreserved sends, failed restoration, early release,
  closed-send loss, wrong room, late release and drain loss. Assume a
  linearizable channel and semaphore. Model failure restores the private
  stack before release. Native code releases first. No other donor can
  use that room until both operations finish. The model gives no bound
  on scheduling delay or the order of application completions.
- [Vigil](../../../../spec/vigil/refill_news.vigil) model checked 50
  states at the four-room bound with one sender held back. Removing
  a place or letting another room exceed its share fails. No Vigil
  judge connection or runtime progress proof.

## Repeat

Use the [shared queue setup](shared_guest.md#repeat) and fresh paths.

```bash
m=bench.blood.current_refill.global_watch
pin=ded3e0dde4fe8e9a781dfc29104b7008b9309a3d79161e65fc2ac021ad1b52f5
python -B -m "$m.shared_guest" "$out/shared" --marked
python -B -m "$m.room_credit" "$out/credit" --marked
python -B -m "$m.room_credit" "$out/store"
taskset -c 0-3 python -B -m "$m.credit_marks" "$out/first.jsonl" --capture "$out/shared" "$out/credit"
taskset -c 0-3 python -B -m "$m.credit_marks" "$out/second.jsonl" --reverse --capture "$out/shared" "$out/credit"
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
python -B -m unittest "$m.test_room_credit" "$m.test_room_credit_model" "$m.test_shared_guest" "$m.test_shared_marks" "$m.test_shared_guest_model"
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
```

Omit `--capture` and its arguments for offline replay. A missed
overlap still returns 1 even when the wire checks pass.
