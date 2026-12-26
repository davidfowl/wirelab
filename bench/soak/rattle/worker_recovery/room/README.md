# What does a smaller worker pool change after #270?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Listener policy](../../../../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection)

Keep the ordinary [native adapter](../../../../../src/rattle/checks/soak.rs)
and change only its worker argument. Both configurations admit 512
connections. A quiet connection can move between workers after a reply.
No count here assigns sockets to particular threads.

## Expected behavior before measurement

RFC 9112 §§6.3 and 9.3 require complete, self-delimited messages for
reuse. On each of eight sockets, expect 100 Continue, a matching length
and checksum for the upload, then a distinct successful GET on that same
socket. Check 20 independent GETs per wave too. Require zero errors,
refusals and unexpected closes. Keep the two-second small GET limit.

The [driver](../resident/measure.py) waits for all eight grants and a
separate GET confirming zero free credit **before** sending any body.
An unfinished buffered upload still occupies a worker. Compare the
original 64 with nine, the least that can accommodate this ordering.
The eight-worker default needs a different test. Keep the 32 MiB charge
even for eight one-byte chunked bodies. Every wave must return all credit.

Use three cold periods of three waves each per process. Keep or replace
upload connections between waves after verified successors. Repeat in
reverse order. Check quiet RSS against 110% of the first quiet reading
and peak against startup plus 64 MiB. Also enforce the [driver's formula](../../../run.py)
at nine workers, startup plus 32 MiB plus 512 KiB per worker. No forced
cleanup or warmup. Mixed and sustained work stays in CI.

## What the checks cover

In [shutdown.rs](../../../../../src/rattle/src/shutdown.rs) the graceful
listener runs one synchronous `Worker::serve` per active worker.
[Buffered collection](../../../../../src/rattle/src/lib.rs) calls
`collect_into` before handing the socket back to
[Room::work](../../../../../src/rattle/src/room.rs).
[Headroom.lean](Headroom.lean) proves that assigning distinct workers
to all live grants and the separate probe is possible exactly when
workers exceed grants. Replay checks 8, 9 and 64 workers against the
driver's slot count. This assumes every granted upload stays active
until the probe. Assignment alone cannot guarantee timely dispatch.

The [room model](../../../../../tla/Room.tla) treats service as a step.
With three connections, two workers and one send each, TLC checked
26,486 distinct states for safety at capacity two and 14,005 for
progress at capacity one under weak fairness of the keeper and each
worker. Removing the turn check or closing unread data violated the
rules. Arming first or forgetting the listener broke progress.
The model omits body waits, allocator behavior and OS scheduling.

## Reproduce

The [recorded executable](sha256) is from
[f27b9441](https://github.com/davidfowl/wirelab/commit/f27b9441).
Reviewer native_build checked the offline Bazel graph and executed
its native library and adapter actions with Rattle 3237c149, cached
standard library and eight unchanged dependencies. The executable
matched its verdict. A clean bootstrap remains under #11.

From the repository root with the pinned tools on PATH, use the
[build instructions](../../../../../src/rattle/README.md) for
`//:soak`. Run the capture only for a short fixed-count comparison.
The 15-second watchdog never selects how many requests to send.

```sh
p=bench.soak.rattle.worker_recovery.room
r=bench/soak/rattle/worker_recovery/room
python -B -m "$p.replay" "$r/records" --lean
python -B -m unittest "$p.test_replay"
python -B tla/check-room.py
python tools/netns.py python -B -m "$p.measure" src/rattle/bazel-bin/soak /tmp/room-results
python -B -m "$p.replay" /tmp/room-results --lean
```

Linux denied network namespace creation here. The captures ran serially
on ephemeral loopback ports. Supply `--sha256` to replay a separately
verified build with a different digest. Capture exits 1 on missed limits.
Replay checks the record and can succeed with recorded misses.
