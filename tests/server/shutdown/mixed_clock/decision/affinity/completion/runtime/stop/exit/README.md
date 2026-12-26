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

## Two late stops with different pending work

The [isolated repeat](controls.jsonl) reused the same binaries after
both compilers exited. Reviewer native_build repeated the three controls
in a separate [archive](review.jsonl) at
[1c4daacc](https://github.com/davidfowl/wirelab/commit/1c4daacc) on the
same host, verifying both assembly hashes. Times below are milliseconds
from the portable origin. `Cancel` is the start of forwarding.

| Series | Pause | Cancel | Transport | Closed | Released | Listener | Portable stop |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Isolated | None | 1,030.88 | 1,031.14 | 1,038.67 | 1,038.71 | 1,040.39 | 1,050.3 |
| Isolated | Forward | 2,225.22 | 2,259.40 | 2,416.26 | 2,416.29 | 2,420.12 | **2,444.8** |
| Isolated | Slot | 1,007.74 | 1,007.93 | 1,017.70 | 2,233.62 | 2,245.79 | **2,323.6** |
| Review | None | 1,008.13 | 1,008.37 | 1,017.64 | 1,017.69 | 1,019.32 | 1,032.7 |
| Review | Forward | 2,211.30 | 2,211.79 | 2,221.40 | 2,221.45 | 2,223.77 | **2,237.2** |
| Review | Slot | 1,018.10 | 1,021.43 | 1,058.64 | 2,267.04 | 2,312.51 | **2,382.0** |

All four forced timeouts remained failures. Both ordinary stops
restarted. In the isolated slot control, the reader saw `interrupted 1`
at 1,009.36 ms. The listener was late by 245.79 ms. Of that, 233.62 ms
elapsed before slot release and 12.18 ms after it. The stop line took
another 77.8 ms to observe. These intervals include scheduling.

The reviewer also reproduced the rejected clock sample and found
three edits that still passed. [Tests](test_exit.py) now reject moving
forwarding callback entry before the observer finishes, inserting lease
control data and moving the report return past the slot control's
deadline. The observer registers last on the same token after the three
writes start. Assume synchronous callbacks in reverse registration
order and the original four-millisecond timer tick allowance. Both
relative orders of cancellation return and transport exit still pass.

## What happened without a forced delay?

All [eight unforced stops](native.jsonl) passed and restarted. Both
compiler counters advanced during every resumed read under build load.
The last written report arrived by 510.25 ms. Cancellation returned
before the transport marker in five stops and after it in three.

The slowest stop **during** compilation took 1,422.1 ms. The slot was
released at 1,093.04 ms. The listener result came at 1,152.46 ms,
the host began printing at 1,303.01 ms and receipt followed at
1,421.90 ms. The client accumulated 0.67 ms CPU and no measured
runnable wait around that stop line. Waiting for a pipe differs from
waiting for a CPU.

The slowest stop overall took 1,645.7 ms **after** compilation.
The observer callback started at 1,163.58 ms, its first task sample
began at 1,393.88 ms and the forwarding callback entered at 1,408.38 ms.
That 230 ms before the first sample may include scheduling and runtime
work in the diagnostic itself. Compare with a build omitting that
observer before attributing it to the server. Keep the earlier
2,787.8 ms timeout and the original writer 2 mismatch unexplained.
The reviewer replayed these records without repeating the compiler run.

## Reproduce

Use Linux x86-64, .NET SDK 11.0.101, Lean 4.19.0 and the pinned TLC jar.
Use the [build preparation](../../../README.md#reproduce) for a fresh
`work` directory. Only compiler inputs use 180276ac. Rattle 3237c149
and Blood v0.0.19 produced the same theorem and checks digests as the
preceding stop experiment. The .NET sources are from 3754a5eb.
Namespace creation failed here. The runs used exclusive ephemeral
loopback ports in sequence.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
p=tests.server.shutdown.mixed_clock.decision.affinity.completion.runtime.stop.exit
r=tests/server/shutdown/mixed_clock/decision/affinity/completion/runtime/stop/exit
python -B -m unittest "$p.test_exit"
python -B -m "$p.model.check"
python -B -m "$p.replay" "$r/controls.jsonl" --controls
python -B -m "$p.replay" "$r/review.jsonl" --controls
python -B -m "$p.replay" "$r/native.jsonl"
# Expected failure on the archived worker CPU interval
python -B -m "$p.replay" "$r/rejected.jsonl" --controls
```

For new captures keep the exit status, individual timeouts and all
records, including any that fail replay.

```sh
python tools/netns.py python -B -m "$p.capture" "$work" > "$work/controls.jsonl"
app="$work/probe/tests/library/csharp/bin/Release/net11.0/Checks.dll"
python tools/netns.py python -B -m "$p.capture" "$work" --app "$app" --native > "$work/native.jsonl"
```
