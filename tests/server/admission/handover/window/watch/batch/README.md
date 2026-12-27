[Returning clients](../) / [#303](https://github.com/davidfowl/wirelab/issues/303)

# How many idle connections should one arrival displace?

On a full 512-slot Blood listener, **one arrival ended 64 connections**.
One eighth of a full room gave the watcher permission to close 64. The
queue told it someone was waiting. That observation said nothing about
how many clients were waiting.

We tried filling each vacancy before deciding whether to make another.
The first version limited a turn to 32 attempts. It saved 63 connections
for one arrival, but made a burst of 33 wait through another scan.
Raising the ceiling to 64 kept the savings and recovered that extra wait.

| New clients | Closed on current | Closed on either refill | Current, ms | Refill 32, ms | Refill 64, ms |
|---:|---:|---:|---:|---:|---:|
| 0 | 0 | 0 | — | — | — |
| 1 | 64 | 1 | 151 / 151 | 150 / 151 | 145 / 149 |
| 32 | 64 | 32 | 179 / 159 | 150 / 151 | 150 / 154 |
| 33 | 64 | 33 | 156 / 149 | 294 / 298 | 154 / 150 |
| 64 | 64 | 64 | 151 / 152 | 296 / 297 | 152 / 150 |
| 65 | 128 | 65 | 297 / 296 | 437 / 450 | 298 / 297 |

Each pair gives the **slowest individual arrival** in forward and reverse
launch order in the [second series](wide.jsonl). Each arrival starts before
connect and ends after verifying its complete response. All 1,404 finished
in under one second. With 468 arrivals per build the current listener
closed 1,024 sockets. Each refill build closed 468, leaving **556 more
connections that answered another GET**. No reconnects count as reuse.

Keep the live listener unchanged. Refill 64 is the next candidate for
sustained mixed traffic. The small bursts show similar waits to the current
listener, with less displacement. Two orders on one machine give little
information about rare delays or CPU cost under sustained load.

[Repeated waves with voluntary departures](traffic/) preserved 1,032
more GETs on existing sockets over 30 waves. The candidate also used
more CPU per GET in all four comparisons at 512 slots.

## How a turn works

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
allows asynchronous closure. Our [admission rules](../../../../../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
go further. This experiment asks an additional question for a full room
with a fixed queue and silent occupants. Can the server avoid closing
more sockets than there are waiting clients?

We read [nginx's drain loop](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_connection.c#L1405-L1442).
It starts at low free capacity and takes one eighth of the reusable queue,
at least one and at most 32 when any qualify. That inspired the first
ceiling. Its [reuse test](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/h3_reusable.t)
covers HTTP/3. We ran neither nginx nor its tests.

The [disposable builds](build.py) wait for full occupancy, the ordinary
two observations and the [600 ms protection after a handover](../).
Count the peers old enough under the ordinary wait at the start of the
turn. With none, stop. Otherwise freeze the attempt budget at one eighth
of that count rounded down, with a minimum of one and a ceiling of 32
or 64. The oldest peer can still be protected.

1. Recheck shutdown, retry time, handover, outstanding claim, occupancy
   and queued demand. Recheck vacancies under the table lock.
2. Pick the longest eligible wait. If input has arrived, give that socket
   to a worker. This spends an attempt without retiring the connection.
3. After a retirement, try one accept outside the table lock through the
   existing address and admission checks. Stop if a vacancy remains.
4. Return to the normal poll loop with a fresh clock and next deadline.
   An accepted connection can have the earliest deadline.

## What the proof covers

[Lean](Batch.lean) proves that one turn from full occupancy closes at
most the smaller of the initial budget and the waiting count, even with
rescues or an early stop. Under greedy success it proves that exact count
and constructs a run attaining it. The model assumes a fixed queue, one
acceptor and no other occupancy changes. A vacancy reserves one waiter.

A [separate instrumented build](trace.py) reported each budget and whether
the listener was full after each inline accept. For 65 arrivals, the
[32-slot trace](turns.jsonl) took 32 + 32 + 1 and the
[64-slot trace](wide-trace.jsonl) took 64 + 1. [Replay](replay.py)
compares all 18 recorded turns with Lean, inferring remaining demand
from submissions minus prior refills. The client cannot observe the kernel
queue at the instant of a scan. These observations do not establish
timing, socket identity, peer cancellation behavior or refinement of the
compiled concurrent server. In a separate checkout at `61a2c4a3`,
reviewer `progress_review` reproduced the eight archived checks and
pointed out that closing the same group in reverse order would still
pass. Full occupancy also cannot tell us which peer took a vacancy.
[Negative controls](test_batch.py) include
a missing refill, a wrong ceiling, an extra closure and a late reply.

## Workload and costs

The [driver](run.py) starts a fresh native listener for each case,
using the default for 512 slots and an explicit limit otherwise. Each
original socket completes a GET in sequence, the first with a 20 ms
lead. After 300 ms idle the client submits the entire burst before
reading replies. Each stamp records start, send completion and verified
reply in nanoseconds from burst start. This includes client scheduling,
socket setup and response checking. It cannot isolate server time.

After another 300 ms, EOF or reset counts as a closed socket. The closed
sockets formed a prefix of the warmup order. Every survivor and newcomer
must complete one more GET on the same socket. The no-arrival control
checks all 512 incumbents. These checks cover 101,632 complete replies
across the two burst series, including warmups and reuse.

- [First series](runs.jsonl) — 78 launches at 8, 16, 128 and 512 slots.
  With 484 arrivals per build, current and timing-only each closed 1,074
  sockets. Refill 32 closed 484. All 1,452 arrivals met the deadline.
  A fresh room has no previous handover to activate the timing change.
- [Second series](wide.jsonl) — 48 launches at 512 slots, with bursts of
  0, 1, 8, 31, 32, 33, 64 and 65. Both series reverse policy order in
  the second block. Both drivers returned 1 because the controls exceeded
  the proposed one-for-one limit. Replay retains those failures.

Server CPU covers the burst through the last verified response. PSS is
proportional resident memory after settling. These rows use only nonempty
512-slot bursts, 468 arrivals per row. Neither metric measures allocations.

| Series | Build | CPU µs/arrival | Post-burst PSS KiB |
|---|---|---:|---:|
| First | Current | 108.76 | 1,739–1,856 |
| First | Timing only | 86.87 | 1,740–1,859 |
| First | Refill 32 | 85.07 | 1,736–1,856 |
| Second | Current | 112.66 | 1,804–1,860 |
| Second | Refill 32 | 55.66 | 1,736–1,856 |
| Second | Refill 64 | 96.45 | 1,803–1,859 |

The same refill 32 binary varied from 85 to 56 µs per arrival. In the
second series its 31-client maximum varied from 52 to 151 ms. Keep the
raw timings and avoid ranking the builds by CPU.

The shell running the [first eight-slot controls](controls.jsonl) returned status 1
with no diagnostic even though all 26 records pass replay. The cause
remains unresolved. The [unchanged repeat](again.jsonl) and
[64-slot variant](wide-controls.jsonl) exited cleanly. Each series
preserved all ten planned returns and met all twelve second-waiter
deadlines. Busy and split schedules have their own progress checks.
Both variants also passed the separate address-limit, idle-slot,
quiet-connection and 22 shutdown handover cases.

## Reproduce

Use Linux, Python 3.12, Blood 0.0.19 and the repository's Lean.
The unchanged and timing-only binaries were reused from the
[earlier run](../) at `818d1ca4`. The refill builds used the same server
sources at `9f49d86f` and `2fc1531b`. Only the client pool changed under
`src/blood` between the earliest and latest revisions. To check the
stored measurements from the repository root, run

```sh
source env.sh
m=tests.server.admission.handover.window.watch
b=$m.batch
python -B -m unittest "$b.test_batch"
python -B -m "$b.replay"
```

Build in a fresh directory before timing. The burst driver pins the
client to CPU 0 and the server to CPU 1. The eight-slot controls retain
the [earlier placement](../#commands). Keep the lock shared with other
timing jobs on the host. Inspect both nonzero burst exits and the
replay report before interpreting the result.

```sh
work=$(mktemp -d)
for p in current bounded; do python -m "$m.build" "$work" "$p"; done
python -m "$b.build" "$work"
python -m "$b.build" "$work" --wide
python -m "$b.trace" "$work" --build
python -m "$b.trace" "$work" --build --wide

mkdir -p ../scratch/wire
capture_batch() {
  flock ../scratch/wire/timing.lock taskset -c 0,1 \
    unshare --user --map-root-user --net python tools/netns.py \
    python -B -m "$b.$1" "$work" "${@:3}" > "$work/$2.jsonl"
}
capture_batch run runs || echo "Inspect the first series"
capture_batch controls controls
capture_batch controls again
capture_batch trace turns
capture_batch run wide --wide || echo "Inspect the second series"
capture_batch trace wide-trace --wide
capture_batch controls wide-controls --wide
python -B -m "$b.replay" "$work"
```
