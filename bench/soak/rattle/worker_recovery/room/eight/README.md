# Can eight workers handle eight concurrent uploads?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Original comparison](../README.md)

## Expected behavior

Use the native adapter with the default worker count of eight, its
512-connection ceiling and the same 32 MiB request budget. RFC 9110
§10.1.1 governs Expect. Local policy for these valid requests with room
is to grant each one before receiving its body. RFC 9112 §§6.3 and 9.3
govern framing and reuse. Require the matching length and checksum,
then a distinct successful successor on every upload connection.

Seven unfinished uploads should leave exactly 4 MiB visible to a GET on
a separate connection. Wait for that response, then require the eighth
100 Continue before sending any bodies. Check all 20 small GETs within
the existing two-second limit and observe 32 MiB free again after every
wave. Refusals, lost sockets and incorrect replies fail the run.

Keep the original three periods of three waves per process, both socket
turnover settings, fixed and chunked bodies and the one-byte control.
Compare ordinary buffering with the isolated growth patch in alternating
order. Allow 10% growth from the first quiet check, with no warmup or
forced cleanup. Check peak RSS against both startup plus 36 MiB
(32 MiB plus 512 KiB per worker) and the original plus 64 MiB ceiling.

## Why move the probe?

[Worker::serve](../../../../../../src/rattle/src/shutdown.rs) calls the
[buffered path](../../../../../../src/rattle/src/lib.rs) synchronously.
An upload reserves its charge before Continue and keeps a worker while
waiting for data. [Room](../../../../../../src/rattle/src/room.rs) can
park a quiet connection between messages. It cannot serve the credit GET
on a worker still collecting a body. [Lean](../Headroom.lean) proves a
distinct worker assignment exists with seven grants and one probe on
eight workers. The [TLC model](model/) also checks that the driver can
finish under its scheduling assumptions. Restoring the old order stalls
the model after all eight grants.

The [driver](../measure.py) records elapsed monotonic nanoseconds from
wave start to the seventh grant, the credit response and the last grant.
These include client scheduling. They do not measure server service time.
The eighth reservation is inferred from Continue and the implementation.
This cannot detect a premature refund between the last grant and the
first body. Keep the original zero-credit observation at nine and 64
workers. This experiment changes no server defaults or CI jobs.

## Reproduce

Use the [native builds and pins](../README.md#compare-the-allocation-change).
Set `baseline` and `candidate` to the corresponding absolute executable
paths. Only the worker count matches the [library default](../../../../../../src/rattle/src/phase.rs)
by design. The [adapter](../../../../../../src/rattle/checks/soak.rs)
supplies the remaining limits. Use a new output directory on each run.

```sh
p=bench.soak.rattle.worker_recovery.room
r=bench/soak/rattle/worker_recovery/room
python -B -m unittest "$p.test_eight" "$p.test_replay"
python -B -m "$p.eight.model.check"
python tools/netns.py python -B -m "$p.measure" "$baseline" /tmp/eight --bounded "$candidate" --eight
python -B -m "$p.replay" /tmp/eight --bounded "$(cat "$r/bounded.sha256")" --eight --lean
```

Capture exits 1 on a missed limit. Replay validates the record, including
any misses. The separate mode prevents substituting a seven-grant reading
for an eight-grant one.

## What a passing credit check can miss

In the [first series](records/) all 180 waves returned the full 32 MiB.
All 6,480 counted replies passed. **Each build missed quiet growth on
seven of eight full starts.** The ordinary collector missed its worker
peak plan five times. The [experimental cap](../../allocation/bounded/)
missed once. Neither exceeded startup plus 64 MiB.

Two examples explain why both checks matter.

* Ordinary chunked start 15 passed growth at 7.8%. Its **first** quiet
  reading of 39,768 KiB already exceeded the 37,944 KiB plan.
* The capped fixed-length starts ended within 12 KiB of each other.
  Start 1 stayed at 34,276 KiB and passed. Start 18 rose from 30,176 to
  the same 34,276 KiB and failed. A consistent final footprint can still
  fail recovery. With chunked framing, capped start 14 reached 56,168 KiB
  against 37,948 KiB allowed. A cap on one vector cannot bound process RSS.

Linux reported identical quiet RSS from status and the subsequent
smaps_rollup in all 60 periods. The largest sampling gap was 155.9 ms
rounded up. These readings cannot identify live objects or exclude
shorter peaks. Replay checks the original quiet growth and peak limits.
It does not require independent measurements to agree exactly.

### How much time is left for small GETs?

Reviewer independent_wave found that [78674e97](https://github.com/davidfowl/wirelab/commit/78674e97)
accepted moving the last grant to one nanosecond before the end of
each wave. The first period still claimed a 9.85 ms maximum. Moving
just two such grants left one wave for the maximum but made the
3.45 ms median impossible. The [tests](../test_eight.py) reproduced
both gaps before the [replay change](../replay.py).

All 20 GETs in a wave start after the last grant. With three equal
groups, at least 40 of 60 durations fit within the second largest
remaining interval. Check the median against that interval and the
maximum against the largest, allowing 5 µs for decimal rounding.
A plausible one-nanosecond change still passes. The timestamps bound
these durations without reconstructing individual GETs.

## Independent repeat

Reviewer independent_wave used a separate archive at 78674e97 on the
same host with both verified executables. [All 6,480 replies](review/)
passed and 180 waves restored credit. Both series exited 1. Network
namespaces were unavailable. Each ran alone on ephemeral loopback ports.
Offline checks shared the host. The largest repeat sampling gap was
125.9 ms rounded up.

Cells show ordinary / capped measurements. Each full row covers four
starts per build across both socket settings, each tiny row two starts
per build. Peak misses use the eight-worker plan. Server CPU covers
the whole process divided by counted replies. Driver wait sums Linux
runnable delay in the active windows, separately from driver CPU in
the raw samples. GET p99 is the worst of the period maxima.

| Series | Upload | Growth misses | Peak misses | Highest KiB | Server µs/reply | GET p99 ms | Driver wait ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First | Fixed | 4 / 3 | 2 / 0 | 45,536 / 34,276 | 6,319 / 5,262 | 31.24 / 25.93 | 312 / 151 |
| First | Chunked | 3 / 4 | 3 / 1 | 46,956 / 56,168 | 3,946 / 5,398 | 19.46 / 24.77 | 692 / 444 |
| First | One byte | 0 / 0 | 0 / 0 | 1,468 / 1,472 | 419 / 305 | 4.09 / 3.85 | 75 / 122 |
| Repeat | Fixed | 3 / 0 | 0 / 0 | 37,844 / 34,272 | 4,031 / 4,121 | 9.92 / 23.24 | 106 / 134 |
| Repeat | Chunked | 3 / 2 | 2 / 0 | 40,288 / 37,256 | 5,366 / 5,039 | 9.22 / 113.73 | 268 / 436 |
| Repeat | One byte | 0 / 0 | 0 / 0 | 1,472 / 1,472 | 226 / 208 | 4.50 / 6.89 | 6 / 6 |

**Keep the cap experimental.** Across both series it reduced peak
RSS in 12 of 16 full pairs but missed growth nine times. In the repeat
every capped fixed start passed and each capped chunked pair had a
higher GET p99. CPU direction reversed by series for both full sizes.
The one-byte control held the same credit yet stayed under 1.5 MiB.
The shared host and different probe order preclude a speed comparison
with other worker counts.

Next distinguish memory held by active collections from pages retained
after they finish. Measure allocation and return per worker without
stopping all handlers. Keep the [busy worker investigation](https://github.com/davidfowl/wirelab/issues/291)
and overnight qualification separate.
