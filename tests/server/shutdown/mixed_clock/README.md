# Did writer 2 succeed?

[The original .NET run](https://github.com/davidfowl/wirelab/issues/235) failed
during concurrent builds. Writer 2 delivered 16 MiB and EOF. The next line
was `interrupted 3` where the driver expected `written 2`. Could the driver
have seen the same bytes and line if writer 2 had succeeded? **Yes.**

[The adapter](../../../library/csharp/ShutdownProbe.cs) reports an application
write task. [The library](../../../../src/csharp/HttpResponseBody.cs) checks
cancellation again after the transport returns. The task can still fail
there. Conversely, when a task succeeds, the continuation that reports
success still has to run. Reader 3 waits for that line before it resumes.

[Which clock explains a late or partial reply?](OUTCOMES.md) · [What changed during real builds?](BUILD-LOAD.md) · [When does load alone fail it?](CONTENTION.md) · [What the next failed schedule will record](../../../../spec/SHUTDOWN.md#does-a-complete-body-and-eof-establish-writer-success)

## Two ways to get the same failure

In the first matched set without an added competitor, times in milliseconds
from sending stop were as follows. Read the [18 raw trials](trials.jsonl)
or [run the bounded model](model/) to explore other event orders.

| Hold | Transport 2 returns | Client reads last byte | Task outcome observed | Report begins | Client sees EOF | First status |
|---|---:|---:|---|---:|---:|---|
| None | 30.78 | 41.25 | 38.54 success | 38.54 | 41.26 | written 2 |
| Report | 42.13 | 52.07 | 50.23 success | 1,077.36 | 1,086.98 | interrupted 3 |
| Final check | 53.42 | 56.33 | 1,071.73 cancelled | 1,071.73 | 1,188.19 | interrupted 3 |

Both controls hold reports 1 and 2 until 3 has printed. The second also
holds writer 2 between the transport await and the last check until its
own token is cancelled. Neither control sleeps. [The driver](capture.py)
runs the [portable schedule](../../../../conformance/shutdown.py) with
the original 1,000 ms for both resumed writers and 1,000 ms additional stop
allowance. Only **after** a failed comparison does it collect the remaining
two reports and stop line before the process is killed. No retry, restart
credit or continuation to reader 3 on failure.

All six ordinary trials passed, including restart, at 1,020.0–1,100.8 ms
to stop. Both controls reproduced the mismatch six times each. These are
deliberate failures. They show why the first line cannot determine the
second writer's outcome. The cause of the earlier failure under concurrent
builds remains open. A single runnable competitor cannot recreate that load.

## Repeat on Linux

From the root, source `env.sh` with the .NET 11 toolchain installed. The
[builder](probe.py) instruments a disposable copy. No shipping changes.
The archived trials use the library at a35ed9a, SDK 11.0.101 and runtime
11.0.1 on Linux 6.18.64 x86-64 with four CPUs of quota on a shared host.
The observer and each fresh adapter share one CPU. [Pairs](../competition.py)
alternate which set runs first, with or without an extra task on that CPU.

```sh
python -B -m tests.server.shutdown.mixed_clock.replay
python -B -m unittest tests.server.shutdown.mixed_clock.test_replay
python -B -m tests.server.shutdown.mixed_clock.model.check
DOTNET_PROCESSOR_COUNT=2 python -B -m tests.server.shutdown.mixed_clock.capture --pairs 3 > /tmp/mixed.jsonl
```

[Replay](replay.py) checks the archived rows. Capture checks each fresh
row after printing it. Use a private loopback namespace when available.
The client picks an ephemeral port. Keep unexpected failures for review.

## Reading the clocks

The two Linux monotonic clocks use nanoseconds. Subtract `start` from each
timestamp. `arm` and `armed` bracket CancelAfter. The shared `callback` marks
one callback running, which can lag cancellation. Each [writer](Clock.cs)
records transport resumption, token state on leaving the probe, observation
of the application task and both sides of stdout publication. These are
continuation timestamps. They do not tell us when the kernel queued bytes.
The reader records the first and last nonempty reads and EOF separately.
It may see a line before the printing thread resumes. The instrumentation
can change scheduling. Use these rows for event ordering, not throughput.

## Independent check

At [1988ab9](https://github.com/davidfowl/wirelab/commit/1988ab9), reviewer
`mixed_review` used a fresh archive and one pair. Both ordinary runs passed
(1,024.8 and 1,039.0 ms). The four controls produced the two expected outcomes.
The reviewer also moved EOF to the last byte while the writer was still held.
Replay accepted that impossible order. It now requires each transport probe
to leave before EOF and [rejects the edited trace](test_replay.py).
