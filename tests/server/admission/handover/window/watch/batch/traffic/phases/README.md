[Changing demand](../) / [#303](https://github.com/davidfowl/wirelab/issues/303)

# Where did the CPU time go?

Most server CPU accrued while clients reused open sockets. We have
**no reliable overall CPU winner**. Refill 64 spent less CPU per GET in
the longer series and more in the shorter one. Even without arrivals,
the same build sometimes spent over ten times its median CPU per
returning GET. We kept those samples.

| Runs | Listener | Timed GETs | Server µs/GET | CPU during reuse | Worst arrival ms | Server PSS KiB |
|---|---|---:|---:|---:|---:|---:|
| 30 waves | Current | 62,208 | 58.44 | 81.1% | 154.49 | 1,872–1,903 |
| 30 waves | Refill | 62,208 | 49.78 | 92.2% | 149.36 | 1,784–1,900 |
| 5 waves | Current | 31,104 | 41.72 | 72.0% | 172.79 | 1,783–1,899 |
| 5 waves | Refill | 31,104 | 43.18 | 84.6% | 199.41 | 1,815–1,899 |

The [earlier comparison](../) found higher CPU for refill in all four
pairs. There was a difference in what the servers did after a burst.
Current had just closed many more sockets. While survivors sent another
GET it often had free places. Refill was usually full.

We ran the same [five waves](../#eight-new-clients-at-a-full-listener)
two ways. In one, all survivors and newcomers issue their GET before
replacing lost sockets. In the other, restore the room to 512 first.
Either way the driver checks the same number of responses. Each
replacement issues one GET, counted separately from successful reuse.

- [Eight longer launches](phases.jsonl) covered six cycles apiece,
  in both orders. Across all four launches of each build, refill used
  less CPU per GET on average. It lost both comparisons in the second
  block.
- [Twelve short pairs](short.jsonl) put the builds next to each other,
  with a fresh process per cycle. Refill spent less CPU during admission
  and departures in 10 pairs, during restoration in all 12, during reuse
  in four and overall in five. Both orders preserved 172 more sockets per
  cycle on refill. All 2,304 arrivals across both series met the strict
  one-second deadline.

## What the clocks measure

The client reads the server's process CPU clock, its own CPU clock and
monotonic elapsed time, in nanoseconds from the end of warmup. Each
wave has six [marks](../run.py).

| Interval starts at | Work until next mark |
|---|---|
| `start` | Idle pause and check that all clients are still connected |
| `send` | New arrivals, verified responses and voluntary departures |
| `settle` | 80 ms pause and scan for ended sockets |
| `reuse` | One GET per surviving client and newcomer |
| `restore` | Connect replacements to reach 512, verifying a GET on each |
| `end` | Time until the next wave, including occasional memory sampling |

The two middle operations after settling swap order. CPU that runs
after a boundary belongs to the next interval, even if earlier work
caused it. These samples cannot identify the cost of a particular
function. PSS measures proportional resident memory. The workload
includes intentional pauses and does not measure peak capacity.

Reviewer `admission_gap_reviewer` reproduced the original six tests at
`66058a91` and demonstrated that moving 428 ms from reuse to restoration
could pass a monotonic clock check. [Replay](replay.py) now flags server
CPU exceeding interval wall time by more than 1 ms on the single CPU.
The tolerance is a diagnostic choice for non-atomic reads. A delayed
sampler may require inspecting a flagged run. Small misassignments can
still pass.

## Does a full room make returning GETs expensive?

[Keep 448 clients active](held.py). Change only the silent clients to
hold 448, 511 or 512 sockets. Cycle through all six orders twice per
build. Wait 300 ms after each change, then verify two GETs per active
client with no arrivals or intentional departures in the timed interval.

| Median server µs/GET | 448 held | 511 held | 512 held |
|---|---:|---:|---:|
| Current | 35.24 | 24.93 | 26.15 |
| Refill | 25.58 | 30.20 | 31.63 |

[All 64,512 replies](held.jsonl) completed on the original active
sockets. The last slot cost more CPU in 5 of 12 matched triples on each
build. Client counts describe held sockets. The driver cannot timestamp
the moment a departure freed its place inside the server. Occupancy
alone does not consistently explain the earlier result on this host.

## Can we check which socket was replaced next?

The [previous model](../Churn.lean) checks final counts. Eight closures
then eight admissions can give the same totals as eight alternating
pairs. A [diagnostic build](trace.py) now records a retirement after
vacating the physical slot and an admission after successful registration
and seating. Both stamps are taken under the table lock. Logging adds
work there, so we excluded this build from performance measurements.

[Five native bursts](order.jsonl) covered 3 arrivals at 16 slots and
1, 8, 33 and 65 at 512. All **110 retirements alternated with admissions
into the same slots**. Sequential warmup linked the original clients
to the slot numbers. The observed order matched the order of the oldest
clients in that warmup. All 2,064 follow-up GETs completed.

[Lean](Order.lean) checks the event sequence against transitions indexed
by vacancies and remaining waiters. For every prefix it proves that
retirements stay at most one ahead of admissions from a full room. A
[test](test_phases.py) swaps two events but keeps slot sequences,
counts and clocks. Lean rejects the resulting double retirement.

The model fixes demand up front and has no unrelated departures. We
check order and slot mapping separately. We cannot establish actual
queue depth at the instant of each closure, the identity of the incoming
peer, or equivalence of the traced and untraced programs. Mixed-departure
runs still have only aggregate observations.

## Reproduce

Use Linux, Python 3.12, Blood 0.0.19 and Lean 4.19. The ordinary builds
are the same binaries as the [preceding experiment](../) at server
revision `7425e677`. Replay from the repository root.

```bash
source env.sh
m=tests.server.admission.handover.window.watch
b=$m.batch
p=$b.traffic.phases
python -B -m unittest "$p.test_phases"
python -B -m "$p.replay"
```

For new observations, use a fresh directory and the same timing lock
as other experiments. Client and server use CPUs 0 and 1 respectively.
Both wave commands returned 1 because current closed more sockets
than arrivals. Inspect the recorded rows for that condition and any
deadline misses. The controls and order capture exited cleanly.

```bash
work=$(mktemp -d)
python -m "$m.build" "$work" current
python -m "$b.build" "$work" --wide
python -m "$p.trace" "$work/order" --build
mkdir -p ../scratch/wire
measure_phases() {
  flock ../scratch/wire/timing.lock taskset -c 0,1 \
    unshare --user --map-root-user --net python tools/netns.py \
    python -B -m "$p.$1" "${@:2}"
}
measure_phases run "$work" > "$work/phases.jsonl" || echo "Check long series"
measure_phases run "$work" --short > "$work/short.jsonl" || echo "Check short pairs"
measure_phases trace "$work/order" > "$work/order.jsonl"
measure_phases held "$work" > "$work/held.jsonl"
python -B -m "$p.replay" "$work"
```
