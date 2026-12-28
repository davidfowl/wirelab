# Can an expired promise cost two places?

The matched control closed two connections for a single arrival
when the volunteering worker was delayed. The guarded build closed
only the volunteer in both independent captures. The admission
benefit does not translate to a consistent rate lead over Hyper.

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
capacity tradeoff. Worker recovery is outside this experiment.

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

## Which timer won on the native build?

[admission.py](admission.py) gives client zero a 20 ms lead,
allows every incumbent to age for at least 1.15 s and then sends
the waiter's GET. At the first recorded hold the last owner makes
its final GET. Require the closing response, then shut down the
client write direction. Time the waiter from connect attempt through
the checked three-byte response. After another 550 ms, check every
remaining client on the original socket. A 10 s pause exceeds the
observation interval. The missing return is checked in the marks.
This is a bounded approximation of a worker that never returns.

[First capture](admission.jsonl), one room, 512 slots. The final
owner was 511. The two failed controls are kept in the file.

| Worker pause | Build | Reply ms | Closed original clients | Checked reuses | End PSS KiB |
|---|---|---:|---|---:|---:|
| None | Control | 16.47 | 511 | 512 | 1,812 |
| None | Guard | 5.13 | 511 | 512 | 1,884 |
| 350 ms | Control | 202.18 | 0 and 511 | 511 | 1,892 |
| 350 ms | Guard | 102.06 | 511 | 512 | 1,884 |
| Beyond capture | Control | 202.08 | 0 and 511 | 511 | 1,888 |
| Beyond capture | Guard | 102.00 | 511 | 512 | 1,884 |

At 350 ms the control shows expiry, a second retirement, keeper
promotion and eventual worker return. The guard records expiry and
keeper promotion with one borrowed credit. The late worker refunds it.
The reply alone is insufficient evidence. Both broken runs met time.

Without a voluntary departure, use the unchanged 300 ms settle and
[original burst checks](../../../tests/server/admission/handover/window/watch/batch/replay.py).
In both four-room builds all 0/1/8/65 cases closed the exact oldest
set and verified all 512 survivors or newcomers. Below are maximum
observed per-room pending and draining counts across all marks.
Peaks can occur at different times.

| Waiters | Build | Worst ms | Pending | Draining | Server CPU ms | End PSS KiB |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Control | 151.29 | 1 | 1 | 0.51 | 2,068 |
| 1 | Guard | 151.19 | 1 | 1 | 0.69 | 2,076 |
| 8 | Control | 202.93 | 3 | 4 | 2.73 | 2,032 |
| 8 | Guard | 204.88 | 4 | 3 | 2.20 | 2,096 |
| 65 | Control | 353.37 | 16 | 16 | 15.88 | 2,176 |
| 65 | Guard | 295.99 | 16 | 16 | 20.55 | 2,180 |

Native marks contain room descriptor, monotonic nanoseconds from
the shared origin, action, pending, draining and finishing charge.
A pause runs outside the lock and omits counts. PSS excludes kernel
socket memory. The per-room bound excludes accept syscalls in flight.
Neither quiet build needs to expire a claimed departure, so the
difference in burst times cannot establish a benefit from the guard.

## What the checks establish

[Claim.lean](Claim.lean) proves the local count algebra assuming
a legal starting state. It also proves a strict deadline conditional
on the sum of preclaim, keeper lag and response below 900 ms.
[Claim.tla](Claim.tla) checks a single room with one active promised
waiter, inert followers up to the staging bound, and no unrelated
departure or stop. A 100 ms tick abstracts a keeper that acts at
expiry and service by a second worker by the following tick.
The [Vigil scenario](../../../vigil/models/rattle_claim_expiry.vigil)
uses 50 ms before the claim and 20 ms service. The tie at expiry
allows either owner. There is no return process for the absent case.
These scenarios are model checks. The marks above test the same
events against the native adapter with measured times. No Vigil
judge result or general scheduling theorem is claimed.

TLC explored 462 distinct states. Mutants retain four witnesses,
for spending the waiter twice, filling the borrowed staging place,
losing the promoted slot on a late return, and failing to serve
before the target without a responsive keeper. The old #368 expiry
witness remains a required check. Vigil checks early return, tie,
late return and no return. Its negative controls cover double
retirement, stale release and exactly one second.

The independent model work by admission_model assumes a successfully
announced final reply and an available second worker. The native
pause is after the socket closes. A blocked output before then,
concurrent unrelated vacancies, routing changes, stop, failed seat
registration, and arbitrary scheduling are outside these claims.
The quiet 65 case exercises routing separately. Neither the models
nor the quiet burst establish mixed-load correctness.

From the repository root with TLC_JAR set to the recorded jar, run
the offline checks. Each admission replay deliberately exits 1.
The tests compare exact failed cases.

```bash
source env.sh
b=bench/scale/rattle_claim_expiry
m=bench.scale.rattle_claim_expiry
python -B -m unittest "$m.test_claim" bench.scale.active.test_active
lean -DwarningAsError=true "$b/Claim.lean"
python -B -m "$m.model"
vigil/bin/vigil check vigil/models/rattle_claim_expiry.vigil
python -B -m "$m.admission" "$b/admission.jsonl"
python -B -m "$m.active" "$b/forward.jsonl"
```

For a fresh comparison on an isolated four-CPU Linux host, with
the binaries above, use new destinations. This host denied private
network namespaces. Each run used ephemeral loopback ports and
an exclusive timing lock also honored by native builds.

```bash
export GOMAXPROCS=4 TOKIO_WORKER_THREADS=4
taskset -c 0,1 python -B -m "$m.admission" new.jsonl --capture "$BIN"
taskset -c 0-3 python -B -m "$m.active" first.jsonl --capture "$BIN" "$ACTIVE" "$HYPER"
taskset -c 0-3 python -B -m "$m.active" second.jsonl --reverse --capture "$BIN" "$ACTIVE" "$HYPER"
```

## Independent reproduction

admission_model repeated both tests from a separate archive of
82560a70 using the same three verified native binaries. In
[the second admission run](admission-repeat.jsonl) the same two
controls closed 0 and 511. The guarded trials again closed only
511. Guarded waiting times were 1.01, 159.82 and 151.07 ms for
no pause, a late return and no observed return. Four-room bursts
again met the deadline and exact identity checks. At 65 waiters
the guarded build took 342.93 ms, reaching 16 pending and 16
draining as separate high-water marks.

The reviewer also checked the model and the links to
Slot::hand_over, Room::make_room and Room::leave. In particular,
expiry does not mean the keeper runs immediately. Its next visit
accounts for part of the variation after the 100 ms threshold.

```bash
python -B -m "$m.admission" "$b/admission-repeat.jsonl"
python -B -m "$m.active" "$b/forward.jsonl" --combine "$b/reverse.jsonl"
```

## Same-source active comparison

The [forward](forward.jsonl) and [independent reverse](reverse.jsonl)
schedules use six rotating rounds each. Every launch opens a fresh
loopback listener. The two multi-room configurations split the same
eight request workers, total connection slots and reply limits among
four or eight keepers. Hyper uses its pinned store with four Tokio
workers. The Go driver runs with GOMAXPROCS=4. All 1,584,000 timed
replies were verified. CPU is process CPU per checked reply.
Dispatch is the interval from wave release to client write start,
and exchange ends at response validation. Their percentiles cannot
be added.

Each pair of numbers below is the first and reverse six-launch
median. Times in the two p99 columns are milliseconds.

| Clients | Build | GET/s | CPU µs/reply | Dispatch p99 | Exchange p99 | End PSS KiB |
|---:|---|---|---|---|---|---|
| 100 | Stock | 103,873 / 109,629 | 10.74 / 11.26 | 1.35 / 0.81 | 1.13 / 1.35 | 1,652 / 1,658 |
| 100 | Control 4 | 122,592 / 121,252 | 10.38 / 11.08 | 1.50 / 0.97 | 1.03 / 0.77 | 1,860 / 1,860 |
| 100 | Guard 4 | 106,240 / 123,056 | 11.40 / 11.21 | 2.38 / 0.79 | 1.21 / 0.90 | 1,864 / 1,864 |
| 100 | Control 8 | 125,542 / 134,033 | 11.26 / 11.21 | 1.18 / 0.87 | 0.93 / 0.73 | 2,022 / 2,022 |
| 100 | Guard 8 | 116,418 / 122,880 | 11.18 / 11.21 | 1.75 / 1.05 | 1.48 / 1.12 | 2,026 / 2,024 |
| 100 | Hyper | 111,359 / 137,928 | 9.22 / 8.46 | 1.33 / 0.86 | 1.48 / 1.17 | 2,525 / 2,585 |
| 1,000 | Stock | 73,982 / 78,679 | 12.18 / 12.25 | 16.01 / 8.40 | 18.75 / 13.73 | 2,044 / 2,036 |
| 1,000 | Control 4 | 106,838 / 137,314 | 11.86 / 10.39 | 14.17 / 10.39 | 12.24 / 9.52 | 2,274 / 2,276 |
| 1,000 | Guard 4 | 123,509 / 121,097 | 10.40 / 10.73 | 10.37 / 11.03 | 9.47 / 12.04 | 2,254 / 2,280 |
| 1,000 | Control 8 | 118,397 / 125,086 | 10.99 / 10.94 | 17.61 / 9.54 | 17.79 / 8.56 | 2,468 / 2,472 |
| 1,000 | Guard 8 | 122,231 / 126,328 | 10.84 / 10.89 | 9.62 / 10.06 | 10.06 / 9.32 | 2,474 / 2,476 |
| 1,000 | Hyper | 135,184 / 130,367 | 9.76 / 10.67 | 9.93 / 14.79 | 9.79 / 12.36 | 15,830 / 15,105 |

Across 12 pairs within rounds, both guarded variants beat stock
12 times at 1,000. Median paired rate ratios were 1.551 and 1.649
for four and eight rooms respectively. Against matched controls,
the same ratios were 0.973 and 0.983. Against Hyper, four won
2/12 with a 0.936 median ratio and eight won 5/12 at 0.983.
At 100 each won 5/12 against Hyper, using 22% and 27% more CPU
per reply by paired medians. Changes of order shifted absolute
rates. These small GET bursts on one shared host do not isolate
the cost of the guard or demonstrate production readiness.

The older #368 captures predate #367 and remain separate. Here,
the ownership fix is promising for the isolated delayed release.
Mixed departures and output stalls need a distinct trial before
considering a shipping change.
