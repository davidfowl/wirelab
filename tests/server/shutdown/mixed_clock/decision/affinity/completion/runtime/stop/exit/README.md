# Can the paused writer finish before a late listener stop?

[Issue #235](https://github.com/davidfowl/wirelab/issues/235) · [Stop line](../)

## Expected behavior before running

Keep the local mixed shutdown policy. Start three 16 MiB writes and
stop admission. Read writers 2 and 3 in order and require both written
reports within the original 1,000 ms grace. Leave writer 1 paused until
the stop line. Require interruption, a proper partial prefix (RFC 9112
§8), observation of `stopped TimedOut 0` by 2,000 ms from the portable
stop origin and a successful restart. Keep failures and award no restart
on timeout.

In one disposable Release build, compare the ordinary schedule with a
1,200 ms pause before forwarding cancellation to connection 1 and the
same pause after its socket closes but before releasing its slot. Both
should fail the original stop check. Only the latter should show a
completed transport await, a disposed buffer and a closed socket before
the limit. Neither control attributes the old missing stop or writer 2
mismatch. Repeat without pauses before, during and after compiler work.

## Which operation is still pending?

[Capture](capture.py) applies the [existing stop-line diagnostic](../capture.py)
to a disposable copy. [Paused.cs](Paused.cs) also remembers the
NetworkStream and socket used by the numbered 16 MiB response for writer 1.
Each process has just one such write. Matching by object identity avoids
assuming an accept order or a particular worker. Holding these references
until process exit changes object lifetime. The probe also adds a boxed
state to the cancellation registration and reads the clock on this path.

* In [RunSessionAsync](../../../../../../../../../../src/csharp/Application.cs)
  record entry to the host token callback for this connection, the start
  of `lifetime.Cancel()` and its return. The separate observation on
  the listener token cannot mark cancellation of this individual write.
  The forwarding control sleeps inside the callback and can delay other
  callbacks too.
* The [transport marker](../../../../../../Clock.cs) follows the actual
  await, including its exceptional exit. It can race the return from
  cancellation. The producer's [buffer disposal](../../../../../../../../../../src/csharp/HttpResponseBody.cs)
  follows the end of the buffer lease. The adapter's report runs
  independently of that disposal.
* In [ConnectionSlot](../../../../../../../../../../src/csharp/Server.cs)
  the first marker after `Serve` sees a socket already disposed.
  The slot control awaits a delay here, before `idle.Release`. Record
  release after the address release site, too. The host's listener
  marker follows the join of all slots and includes continuation delay.
  These are observations after the operations, with no guarantee about
  when the kernel delivered the last bytes.

[Replay](replay.py) keeps both stop checks, the portable verdict, the
original worker CPU bounds and the client's separate CPU and runnable
wait samples. The [Lean proof](Exit.lean) splits lateness through the
listener marker into six disjoint intervals. It assumes ordered markers
on one nanosecond clock, using the original portable start. It excludes
subsequent reporting and reader delay. [TLC](model/) checks the ordering
assumptions and alternative schedules. Neither estimates the time spent
executing code within an interval.

## A rejected control

The [first set](rejected.jsonl) produced a passing portable stop and
two expected timeouts. Keep the entire set rejected. In its ordinary
stop the worker 3 thread CPU delta across reset was 1,028,588 ns. The
outer bracket for those two CPU samples was 1,027,215 ns. Replay rejects
the 1,373 ns excess. Even the wider markers around both probes were
only 1,027,445 ns apart. We have no explanation for that discrepancy.
Do not adjust the bounds or use that run to qualify the worker clock.
