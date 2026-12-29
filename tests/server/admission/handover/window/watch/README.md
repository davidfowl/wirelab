[Admission experiments](../) / [#303](https://github.com/davidfowl/wirelab/issues/303)

# Can Blood protect a returning client without delaying every new one?

For these historical comparisons use [the RC1 source](https://github.com/davidfowl/wirelab/tree/819e2e5d/tests/server/admission/handover/window/watch)
for both the listener and the patch scripts. The scripts expect the
watcher before integration. For current builds use [qualification](../#test-a-new-blood-build)
and the [time boundary check](boundary.py).

**In this eight-connection test, yes.** After one client gave up its
slot, the experimental watcher let every returning client finish on its
original socket. The cost was about **404 ms** for the next client when
nobody returned. Without an earlier handover, a fresh ninth client
waited 151–185 ms. The [uniform minimum](../floor/) on the older listener
had made even that client wait about 650 ms.

| Ordinary native build | Returning GETs answered | Second waiters under 1 s | Wait with no return, ms |
|---|---:|---:|---:|
| Current | 0/10 | 12/12 | 250–251 |
| 600 ms after progress | 10/10 | 12/12 | 654–655 |
| One second after progress | 10/10 | 10/12 | 1,058–1,077 |

The clock starts when the peer becomes idle. A handover during that
interval activates the extra protection. It does **not** restart the
clock. Keep this change experimental. Only eight connections were
allowed, both orders ran on one shared machine and the CPU results
changed direction. The default 512-slot watcher can retire several
peers per turn. This schedule covers one.

[At 512 slots](batch/), one arrival ended 64 idle connections. Filling
each vacancy before deciding whether to make another brought that down
to one. The size of the batch still mattered for the 33rd arrival.

## Reproduce the choice

[The historical patch tests](test_watch.py) use the Git object at
`e97c1911` or the original file saved by a disposable build. The live
listener's final readiness check must still match. This lets unrelated
reply accounting changes in #396 coexist with the original patch hashes.

The [driver](run.py) uses the real listener at `PORT 0 8`. The eight
workers alone no longer make a listener full. The first eight clients
receive a reply. Client nine sends half a GET. The first client makes
another request, receives an announced close and frees its slot. Client
ten now waits for a complete verified reply. Client two either stays
idle or sends another GET 350, 400 or 550 ms after its first reply.
We also delayed client nine by 200 ms at a fixed 550 ms return time.
The test finishes the split GET and checks all six other survivors.

On the unchanged build client ten had its **entire reply before client
two attempted to send** on all ten returns. Client two started at most
4.19 ms late. This distinguishes losing the slot during the planned
pause from a client waking hundreds of milliseconds late. The driver
cannot date a close precisely from the failed reply. RFC 9112 §9.5
allows asynchronous closure. Protecting this reuse and the strict
one-second admission deadline are local goals.

The [disposable build](build.py) keeps the [ordinary rule](../../../../../../src/blood/idle.blood)
of one second for a move less than 100 ms old, 100 ms otherwise.
The [watcher](../../../../../../src/blood/room.blood) ranks the oldest
eligible guest. The extra check can defer that choice. It cannot
skip to a younger guest in that scan. The watcher still checks for
a queue, waits 50 ms, ranks again and polls the selected socket for
readiness before closing it. Earlier worker traces used a different
final check.

## What was checked?

[Lean](Wait.lean) proves an equivalent threshold for a single candidate
and a conditional budget. For the same idle peer, with no recent move,
allow 600 ms of idle time, 100 ms to poll and 50 ms for the recheck.
The two delays beyond those allowances plus the time from recheck to
verified reply must total **less than 250 ms**. This assumes the other
conditions for retirement hold and clock arithmetic fits in 64 bits.

* The [native test](boundary.py) compares the extracted Blood expressions
  to Lean at 76 timestamp triples, including the 10 ms early-close
  control. All 304 assertions passed. Shortening the ordinary wait
  to 10 ms or including equality at 600 ms each failed the comparison.
  Under load the client observed EOF at 167 ms on a listener altered to
  allow closure at 10 ms. The live test missed that change once and
  caught it at 66 ms on a fixed CPU pair. Scheduling can mask early
  retirement. The native comparison uses explicit timestamps.
* A [separate diagnostic build](observe.py) records the actual operands
  and the last guest taken from the table. [Replay](replay.py) checked
  28 [records](events.jsonl) against Lean. The two no-return schedules
  spent 0.65 and 9.31 ms of the 250 ms allowance. Those scans and
  retirements shared one idle timestamp per run. Logging affects timing.
  A matching timestamp alone cannot establish socket identity.
* The proof does not cover ranking, simultaneous moves, readiness,
  scheduling or eventual progress. The ordinary sockets independently
  check replies, deadlines and surviving connections.

## Costs and failures

The [first series](watch.jsonl) ran 56 launches. All 32 ordinary workload
controls passed, including crowded and pipelined traffic. In each busy
and split case eight clients finished 41 replies each. Split waiters took
1,014–1,124 ms. They have a separate progress check because an incumbent
has already started its next request. They are excluded from the twelve
second-waiter deadlines above.

Each cost row uses 16 clients completing 128 GETs apiece with seed 1.
CPU includes unsuccessful work. Peak resident memory spanned 2,460–2,464
KiB. The last original launch overlapped diagnostic compilation and
lost a reused GET before completing its quota. The cause is unresolved.
The [repeat](repeat.jsonl) ran without our builds. Keep both series.

| Series and order | Policy | Server CPU µs/completed GET | Fresh p99 ms | Reused p99 ms | Lost |
|---|---|---:|---:|---:|---:|
| First 1 | Current | 202.61 | 225.38 | 4.23 | 0 |
| First 1 | Bounded | 232.61 | 291.54 | 5.16 | 0 |
| First 2 | Bounded | 292.23 | 324.12 | 17.57 | 0 |
| First 2 | Current | 446.87 | 527.44 | 18.74 | 1 |
| Repeat 1 | Current | 294.45 | 331.60 | 19.25 | 0 |
| Repeat 1 | Bounded | 322.42 | 299.78 | 9.82 | 0 |
| Repeat 2 | Bounded | 210.29 | 233.48 | 2.77 | 0 |
| Repeat 2 | Current | 219.50 | 251.55 | 3.42 | 0 |

## Commands

Use Linux, Blood 0.0.19, Python 3.12 and the repository's Lean.
The recorded builds used the server at `818d1ca4`. From the root run

```sh
source env.sh
m=tests.server.admission.handover.window.watch
python -m unittest "$m.test_watch"
python -m "$m.replay"
python -m "$m.boundary"
# Negative control. Expect an assertion failure at the bounded comparison.
python -m "$m.boundary" --mutate
# Also expect an assertion failure with the shortened ordinary wait.
python -m "$m.boundary" --early
```

To capture a new series, build before timing. The original client used
CPU 0. The server shared it except in busy, split and fixed-count cost
runs, where the server used CPU 1. Coordinate exclusive timing with other
agents. The full run returns 1 for any missed target, including the
intentional long-wait control. Replay checks the records independently
of whether the experiment passed.

```sh
work=$(mktemp -d)
for name in current bounded long; do python -m "$m.build" "$work" "$name"; done
python -m "$m.observe" "$work" --build
mkdir -p ../scratch/wire
capture_watch() {
  flock ../scratch/wire/timing.lock taskset -c "$1" \
    unshare --user --map-root-user --net python tools/netns.py \
    python -m "$m.$2" "$work" "${@:4}" > "$work/$3.jsonl"
}
capture_watch 0,1 run watch || echo "Check all workload outcomes"
capture_watch 0 observe events
capture_watch 0,1 run repeat --cost-only
python -m "$m.replay" "$work"
```
