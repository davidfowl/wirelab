# When does a free place prevent another retirement?

[Issue #303](https://github.com/davidfowl/wirelab/issues/303) · [Previous full-room comparison](../)

## Expected behavior before capture

RFC 9112 §9.5 allows asynchronous closure. Our stricter local rule asks
the [64-attempt watcher](../build.py) to retire an original quiet peer
only when every slot is in use and a new connection is pending.
Recheck after each admission. Keep the oldest eligible choice, the
50 ms confirmation, the final readiness poll and the 600 ms protection
after a handover. A voluntary departure frees a slot without consuming
an arrival. If a client leaves *after* a retirement, that retirement can
still be valid. Require each complete arrival reply in under one second and
verify every remaining original and newcomer on its own connection.

Compare the unmodified Blood example and the disposable refill build.
Stagger the bursts independently of the departure schedule. Record
client start, actual send and verified reply, and distinguish successful
reuses from connections opened to replace lost peers. Time the ordinary
builds separately from an instrumented watcher. Never credit a close
on the client as an available place until the server records it.
The original one-second extension and unmodified small-room schedules
remain controls. Retain any missed deadline or reuse failure.

## How many original clients kept their sockets?

**Refilling each vacancy before the next selection preserved 586
more original connections** over two matched blocks. Every survivor
answered another GET on the same socket. The strict first-reply
deadline held for all 164 ordinary arrivals. The instrumented watcher
served another 41 and reached the minimum retirement count in each
of its six traces.

Start each [schedule](run.py) at 512 connections. Every client has
completed a GET. The newest originals leave according to an independent
schedule. The table counts forced closures among the other originals
in the [raw captures](departures.jsonl). Each pair is a forward and
reverse policy order. Time zero starts the pressure interval.

| Arrivals | Voluntary departures | Current | Refill 64 | Traced refill |
|---|---|---:|---:|---:|
| None | 4 at 0 ms | 0 / 0 | 0 / 0 | 0 |
| 1 at 0 ms | None | 64 / 64 | 1 / 1 | 1 |
| 4 each at 0 and 230 ms | 2 each at 20 and 250 ms | 64 / 64 | 4 / 4 | 4 |
| 4 each at 0 and 280 ms | 4 at 200 ms | 64 / 64 | 4 / 4 | 4 |
| 4 each at 0 and 250 ms | 4 at 500 ms | 64 / 64 | 8 / 8 | 8 |
| 8 each at 0 and 130 ms | 4 each at 110 and 155 ms | 64 / 64 | 12 / 8 | 12 |

A voluntary departure can free a place before the watcher
has to retire an original connection. In the last trace the watcher spent four free
places before the first retirement. The last four departures reached
the server after the last admission. A different order in one ordinary
run could explain its lower count. The ordinary builds have no event
log to settle that question.

| Ordinary build | Worst start to complete reply | Worst scheduled to complete reply | Server CPU, ms | Client CPU, ms | PSS KiB | Peak RSS KiB |
|---|---:|---:|---:|---:|---:|---:|
| Current | 165.82 ms | 166.19 ms | 33.45 / 35.58 | 28.88 / 25.04 | 1,895–1,917 | 2,512 |
| Refill 64 | 172.08 ms | 172.27 ms | 16.47 / 26.51 | 25.57 / 62.76 | 1,873–1,921 | 2,528 |

Maximum times round up. The client started up to 2.86 ms late on
current and 34.60 ms late on refill. CPU totals per six cases start
before pressure and include 300 ms of settling for late EOF. They
exclude warmup and survivor requests. PSS is sampled before and after
pressure. The process high-water mark includes warmup and reuse.
These trials shared a four-core quota with other work on disjoint CPU
masks. They cannot establish an overall CPU win. Earlier
[repeated reuse](../traffic/phases/) reversed the CPU comparison.

## Does the eight-slot tradeoff still hold?

[Current and the long extension](controls.jsonl) repeated both misses.
On current the second waiter got its reply before each of the ten
returning clients tried to send. The long wait protected all ten and
put two second waiters over one second, at 1,096 and 1,114 ms.
The [same refill executable](wide-controls.jsonl) as in the ordinary
512-slot comparison passed all 26 controls. It retained all ten
returns and served all twelve second waiters within 653 ms. Without
a return the waiter took about 652 ms against 172–233 ms on current.
Crowded, paired, busy, split and idle controls kept their original
checks. The separate split workload allows longer waits while an
incumbent is partway through its request.

Keep [#303](https://github.com/davidfowl/wirelab/issues/303) open.
Integration needs coordination on the live watcher with #270 and #291,
then the full native server checks. These are disposable example builds.

## Does the generated watcher select the right peer?

At 599,999,999 ns after a handover, the oldest peer can still be
protected even when a younger peer is eligible. Defer that turn.
At 600,000,000 ns select the first of the tied oldest peers, provided the
ordinary quiet period has elapsed. Count ordinary candidates before the
veto. Empty seats, closing peers, partial heads parked with `since = NEVER`
and peers still one tick short of quiet must contribute nothing.

[Native fixture](boundary.py) extracts `patience` from Blood's idle
policy and `longest`, `protected_wait` and `retirement_budget` from the
generated watcher. Its `room.blood` matched the ordinary refill build
byte for byte (SHA-256
`e5cdfa59cc138de50c4482c6906afa2f3b07a6315942378e28789d6ece11996e`).
[Wait.lean](../../Wait.lean) supplied 75 timing decisions and
[Batch.lean](../Batch.lean) supplied 201 budgets around multiples of
eight through saturation. Both native tests matched. The first tied
index is a separate local assertion. The fixture reduces the table to
the fields read by these functions. It cannot check locking, final
readiness, delivery of bytes or how the caller interprets a veto.

Five altered functions in the same binary exposed the differences.
Skipping a protected candidate selected the younger peer. Including
equality in the veto missed the first eligible tick. Counting either
the partial head or the closing peer raised a zero budget to one.
Capping at 32 halved the 512-candidate budget.

Reviewer `root` independently reproduced both native tests at
`d8fbc52c` and matched the watcher hash. Two gaps the reviewer
identified remain. A miscount only at 35 eligible peers would fall
between the sampled budgets. The ranking check places the oldest peer
at index four, so a wrong choice with the oldest farther down a longer
table could also pass.

## Which order matters?

One new client starts connecting (`S`). At capacity the watcher retires
an incumbent (`R`). A different incumbent leaves (`D`), then the watcher
admits the new socket (`A`). The listener ends with a spare place.
Swap the retirement and departure. Now that retirement is unnecessary,
even though the final counts are identical.

[Lean](Peak.lean) reads these events in order. Starting full, take the
largest positive excess of admissions over voluntary departures at any
admission. This is a lower bound on the retirements needed to make the
observed admissions possible. If each retirement sees a full table and
pending demand, the watcher stays at most one above that peak in every
prefix. Both bounds are attainable. The proof assumes no cancelled
arrivals, failed registrations or departing newcomers. It does not
predict when the next admission occurs.

[The diagnostic build](trace.py) records slot changes with the table
locked. The `D` branch actually denotes any release outside `give_up`.
[Replay](replay.py) requires those releases to match the exact original
slots whose clients began closing. The readiness socket starts and ends
before sequential warmup. That gives each original client a slot to
check against observed retirements. Every replacement needs a vacancy
and every k completed arrival replies need k prior registrations. The
watcher does not report incoming port numbers. A swap between two
arrivals can still pass. The client and server use the same Linux
monotonic clock. The start of connect gives an upper bound on submitted
demand, not an instantaneous measurement of the listen queue.

[TLC](Admission.tla) separates the first observation from commitment,
allows departures in between, and checks four places and up to three
arrivals. The model assumes enough eligible original clients, no failed
accept, and weak fairness of notice, retirement and acceptance. It
abstracts away elapsed time and selection among candidates. TLC visited
146 distinct states with no violation. Trusting stale occupancy lets
a departure make room before retirement. Reusing a single demand check
across a batch permits another retirement after the last admission.
Both [deliberate changes](model.py) violate the safety invariant.
The first stale-demand counterexample freed a place by departure before
the last admission. A further run with departures disabled required
two retirements for one arrival. Both counterexamples are checked.

## Reproduce

Use Linux x86-64, Python 3.12, Blood 0.0.19 and Lean 4.19.0.
[Server sources](https://github.com/davidfowl/wirelab/tree/561e1983/src/blood)
are identical between ordinary builds except for the watcher policy.
Replay offline from the repository root.

```bash
source env.sh
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
m=tests.server.admission.handover.window.watch
t=$m.batch
s=$t.departures
python -B -m unittest "$m.test_watch" "$t.test_batch" "$t.traffic.test_traffic" "$t.traffic.phases.test_phases" "$s.test_departures"
python -B -m "$s.replay"
python -B -m "$s.model"
python -B -m "$s.boundary"
```

For fresh observations, compile before timing and keep all builds on the
same revision. Use a fresh directory. An early diagnostic failed to
declare the output capability throughout the worker call chain. The
final tracer requests it explicitly in its temporary build.

```bash
w=$(mktemp -d)
python -B -m "$m.build" "$w" current
python -B -m "$t.build" "$w" --wide
python -B -m "$m.build" "$w" long
python -B -m "$s.trace" "$w/instrumented"
mkdir -p ../scratch/wire
measure_admission() {
  flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py python -B -m "$@"
}
measure_admission "$t.controls" "$w" --wide >"$w/wide-controls.jsonl"
measure_admission "$s.run" "$w" >"$w/departures.jsonl" || echo "Check excess retirements and deadline misses"
measure_admission "$s.controls" "$w" >"$w/controls.jsonl" || echo "Check reuse losses and late waiters"
python -B -m "$s.replay" "$w"
```

Reviewer `root` independently reproduced the two original TLC
counterexamples and the Lean examples at `dc90607d`. The reviewer
replayed the raw observations there, confirming 205 arrivals and
the change from 640 to 54 ordinary closures. At the reviewer's
suggestion [tests](test_departures.py) now also remove the last registration
and place it after the verified reply. Both changes fail replay.

The host denied namespaces. All live captures used exclusive ephemeral
loopback ports. The [mixed driver](run.py) pins the client to CPU 0
and server to CPU 1. The [small controls](../controls.py) retain the
original shared and separate CPU placements.
