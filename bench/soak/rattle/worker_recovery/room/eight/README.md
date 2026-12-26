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
