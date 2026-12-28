# Can an expired promise cost two places?

For #370 take the local admission policy in #368. When a full
listener promises a waiting client a place through a final reply,
that client must not cause another idle connection to close. Keep
the strict one-second interval from connect attempt through verified
reply, including when the original worker fails to return during
observation. RFC 9112 §9.6 permits announcing the last reply with
Connection: close. The choice of owner and the time limit are local.

At 512 occupied slots use 8 workers. Confirm a single voluntary
handover under one keeper with old idle peers. Pause immediately
before release for 0 ms, 350 ms, and beyond the capture. The
volunteer is client 511. Recheck every survivor and newcomer on the
same socket. Expect only 511 to close. Count all late and excess
departures. Separately repeat the four-room 0/1/8/65 quiet burst
with exact oldest identities. Measure staging and process memory.
Keep the 50 ms grace and 100 ms drain and claim intervals, and the
16 waiting and 16 draining bounds per room.

Compare the same store application on cf5c3db3 with and without
the guard against the unmodified native store and pinned Hyper at
100 and 1,000 warmed clients. Use six rounds in both orders, 20
waves per launch. Measure dispatch separately from exchange.

## Who owns the place?

The old claim expires after 100 ms. The worker may still be away,
yet it has already promised a final reply. Letting the keeper retire
an idle peer at that point can spend the same demand twice. Waiting
forever for the original worker also fails. The new rule transfers
responsibility for the **same** place to the keeper.

[adapter.patch](adapter.patch) ports the #368 release experiment
to cf5c3db3. It keeps the #367 timer fields on both fresh and
returning connections. [trace.patch](trace.patch) adds marks and
a scheduling pause on the departing worker, after finishing its
socket and before acquiring the lock in Room::leave. Both disposable
builds use these changes. The process environment enables marks only
in the admission tests. There is no permanent server change.

[guard.patch](guard.patch) changes the guarded build as follows.

1. Slot::hand_over marks the head waiter as promised under the room
   lock. It needs an occupied room with a real waiter, no drain in
   progress, no outstanding claim and no previous borrowed credit.
2. Room::make_room uses the same lock. A free slot takes priority.
   Otherwise keep the worker's claim until expiry. On a later keeper
   visit move the head waiter to the existing charged slot. The old
   worker is still accounted for, against the one staging credit
   vacated by this waiter. No other seat closes for that promotion.
3. Both queue-limit checks in Room::admit now include that credit.
   At most 15 more pending waiters fit alongside the finishing
   worker. The independent 16-drain bound stays in force.
4. Room::leave checks the original worker index. After the exchange
   it refunds only the borrowed credit. The replacement's slot
   remains occupied. Without that exchange it uses the original
   departure and promotion path.

The 100 ms claim test compares millisecond buckets. A keeper visit
can occur later than the boundary. The claim word still names the
departing worker after expiry, stopping another voluntary claim until
the first worker returns. Losing one worker forever costs that room
one worker, one staging credit and further voluntary handovers.
Another worker and a responsive keeper are required. This is a local
capacity tradeoff, not worker recovery.

## Reproduce

Start from three fresh archives of cf5c3db3. Stock stays unchanged.
Use the steps below for control and add the third patch for guard.

```bash
b=bench/scale/rattle_claim_expiry
src=$(mktemp -d)
git archive cf5c3db3 src/rattle | tar -x -C "$src"
for name in adapter trace guard; do
  patch --fuzz=0 -p1 -d "$src" < "$b/$name.patch"
done
(cd "$src/src/rattle" && bazel build --lockfile_mode=error :store)
```

Use the [pinned scale tools](../README.md#replay-the-scale-comparisons).
Rattle 3237c149, compiler digest f33002fb, used the previously audited
Bazel action graph a89a22ce and unchanged component inputs. Fresh
native actions checked the library through typing and store through
theorem, verdict and publication. Store each publication and its
matching verdict as BIN/stock, BIN/stock.verdict, and likewise for
control and guard. [pins.py](pins.py) checks these three identities,
the active Go driver and Hyper. Different binaries need separate
measurements. The active workload uses the original #368 driver and
Hyper 1.13.1 on Tokio 1.55.0.
