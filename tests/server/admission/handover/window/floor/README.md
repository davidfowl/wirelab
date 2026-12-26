# What does half a second of extra reuse cost?

**Keep the 600 ms minimum experimental.** It preserved all 24 returns
scheduled at 550 ms and served every queued client within one second.
It also made a ninth client wait about half a second longer when eight
peers had only just become idle, even when none had sent a request.

The [previous rule](../gap/identity/) timed from a handover. With the
same return target, shifting client nine's arrival changed the result
from 0/8 to 8/8. Here we time from the start of **each worker's idle
interval**. [The build](build.py) replaces the ordinary 100 ms threshold
with 600 ms in a temporary copy. It keeps the one-second override during
recent progress, 100 ms polling, oldest-first ranking, second check and
final read. The same minimum applies to silent peers so all workers
use one ordering. [Changing who counts as older](../../../blood_grace/overlap/)
has previously let two workers give up their slots to one waiter.

## What the old test hid

The [usual control](../../../../../library/idle_slots.py) sleeps 600 ms
after filling the listener. Many connections can already retire when
the waiter arrives. [The new schedule](fresh.py) instead gives the first
peer a 20 ms head start and connects the ninth as soon as the remaining
seven are ready. It checks only the oldest ended and verifies a GET on
each surviving socket. Each range covers two ordinary launches in
opposite orders, from before connect through the complete response.

| Eight occupied slots | Current | 600 ms minimum |
|---|---:|---:|
| Just received a reply | 150.7–151.5 ms | 655–657 ms |
| No request sent | 151–152 ms | 655–669 ms |

In [the earlier workloads](controls.jsonl), admission after the 600 ms
sleep took 53–152 ms on the candidate. With seven partial requests and
one newly idle peer it took 653–667 ms. All 22 controls passed. The
split workloads held the first byte of the next request. They took
1,025–1,076 ms and have a separate progress check. Each of eight
incumbents completed 41 replies and the queued client got its reply.

## What can we prove?

[Lean](Floor.lean) proves that the new threshold is the greater of
600 ms and the current rule. For a pause of 550 ms, the time from
worker idle to the client's initial receipt, late wake and delivery
must together consume **less than 50 ms** for the minimum alone to
rule out selection through delivery. Count zero for the first term if
the client read its reply before the worker recorded idle. Handler
entry bounds delivery from above on this workload.

[The socket traces](return.jsonl.gz) include ordinary and instrumented
builds, both launch orders and a competing job on half the launches.
All 40 attempted returns succeeded. In the 12 instrumented 550 ms
returns the largest extra charge was 3.69 ms. One 350 ms return used
53.59 ms of extra time and still arrived well within 600 ms.

In the eight no-return trials, the tenth client waited 652–661 ms.
Assuming the peer is already idle, both checks succeed on other grounds
and neither sees recent progress, allow 600 ms idle plus 100 ms to poll
and 50 ms to recheck. Excess poll delay and the remaining checked reply
must fit strictly inside 250 ms. Their largest charge in the four
traced no-return trials was 2.56 ms. These assumptions do not bound OS
scheduling, repeated moves or application work. A 550 ms sleep alone
cannot guarantee delivery.

[The native check](native.py) ran 92 assertions over 46 clock triples.
Changing the actual comparison from `<` to `<=` failed at equality.
[Replay](replay.py) also checks the recorded selections against Lean.

Reviewer `admission_gap_reviewer` independently replayed `5f8d3dee`
and reproduced the counts. Inserting a second idle mark after handler
entry reduced one measured extra charge from 3.68 to 1.73 ms and still
passed. [The shared regression](../gap/identity/test_replay.py) now
rejects that extra mark in both experiments. An idle period before the
first GET remains valid. The reviewer did not repeat the live runs.

## Two controls changed meaning

[The recorded mutations](mutations.jsonl) preserve both misses.

* Reducing the poll interval alone to 10 ms still left a 600 ms
  eligibility threshold. The old early-retirement control saw 655 ms.
  Reducing both values to 10 ms produced an early close at 61 ms.
* Suppressing all handover announcements was supposed to cause a silent
  close. Instead, the three-second run saw no close at all. One client
  completed 72 replies and another only one. A separate check on the
  same altered binary rejected the missing announcement on client one's
  second reply. It can detect the mistake without waiting for an idle
  peer to expire.

## Four longer runs on separate CPUs

[The same ordinary binaries](load.jsonl) each served 16 clients on
eight slots. Each client completed 960 checked GETs. Each process had
a 180 s budget. The server inherited CPU 3 before worker creation.
The client used CPU 2. This separates placement, without reserving
either CPU exclusively. Other validation work could run concurrently.
Each run used the same client seeds. A 30 ms pause was replaced by
a 100–400 ms pause 5% of the time.

| Order | Rule | Seconds | Replies/s | Server µs/reply | Client µs/reply | Fresh p99 ms | Reuse p99 ms | Peak KiB |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | Current | 71.13 | 216.0 | 389.1 | 770.8 | 325.25 | 15.73 | 2,280 |
| 2 | 600 ms | 72.01 | 213.3 | 368.4 | 712.7 | 330.42 | 15.49 | 2,268 |
| 3 | 600 ms | 70.49 | 217.9 | 312.9 | 642.1 | 305.32 | 10.02 | 2,268 |
| 4 | Current | 71.08 | 216.1 | 287.5 | 650.7 | 278.24 | 12.49 | 2,272 |

All 61,440 replies passed with 12,130 reconnects after announced
closes. Fresh p99 rose by 5.17 and 27.08 ms. Server CPU per reply
fell 5.3% then rose 8.8%. Baseline variation was larger than either
change. RSS measures resident memory. Allocation counts remain unknown. The closed-loop
workload limits offered traffic when the server slows down. It cannot
establish a speed ranking or long-term recovery and never schedules
a 550 ms return.

## Reproduce

Use the revision containing these records on Linux x86-64 with Blood 0.0.19,
Lean 4.19.0 and Python 3.12.14. The listener sources are from `702d9303`.
We used temporary loopback listeners because network namespaces were
unavailable. The earlier current binary had the same hash as the
[original-socket experiment](../gap/identity/).

```sh
source env.sh
p=tests.server.admission.handover.window.floor
python -B -m unittest "$p.test_floor"
python -B -m "$p.replay"
work=$(mktemp -d)
python -B -m tests.server.admission.handover.window.gap.identity.build "$work" current
python -B -m "$p.build" "$work" plain
python -B -m "$p.build" "$work" probe
python -B -m "$p.native" "$work"
for group in return controls fresh; do
    taskset -c 0,1 python -B -m "$p.run" "$work" "$group" > "$work/$group.jsonl"
done
taskset -c 2,3 python -B -m "$p.load" "$work" > "$work/load.jsonl"
```

Run the following controls separately. The equality mutation should
fail an assertion. The original mutation suite returned 1 on the two
changed outcomes above. The direct announcement control returned 0.

```sh
python -B -m "$p.native" "$work" --mutate
taskset -c 1 python -B -m "$p.mutations" "$work"
taskset -c 1 python -B -m "$p.mutations" "$work" --direct
```

The [shipping policy](../../../../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
remains unchanged. [Issue #303](https://github.com/davidfowl/wirelab/issues/303)
still needs a way to preserve reuse without the added wait for new
arrivals. Treat the 550 ms target as a local experiment. RFC 9112 §9.5
does not promise it.
