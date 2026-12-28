# Which part of a 30 ms pause ran late?

In #303 a waiting client must receive its verified reply before
one second even when all eight incumbents have started another
request. Keep the [split schedule](../split.py), all 328 incumbent
replies, the original client clock and the eight-seat aggregate
limit. RFC 9112 §§9.3.2 and 9.6 still govern response order and
closure. Never subtract an observed delay from the verdict.

Compare the [prefix mirror](prefix_mirror.md) example to a copy
with the existing worker clocks, then use the same marked binary
with the repository's native 30 ms client sleep probe. Keep the
ordinary Python timestamps around every pause. Test one, two and
four watches with eight workers total. Reverse all nine launches
on an independent build. Check the time up to the first final
suffix attempt separately from the time to waiter verification.

Before interpreting the data, split sleep overrun into time from
deadline to the first native return clock, the interval bracketing
CPython thread restoration, and remaining wrapper time. Keep
thread CPU and Linux runnable wait counters separate from elapsed
intervals. Compare them with worker progress on the same preceding
39 exchanges. If one component vanished with all other durations
fixed, would every incumbent still attempt the final suffix late?

## First order

[The capture](wake-budget.jsonl.gz) missed two of nine waits.
All three ordinary runs passed. With two watches and both probes,
the first final attempt began at 1003.425 ms. Even removing the
time from worker call through output preparation on every earlier
exchange would leave the earliest of eight attempts at 1000.723 ms
on those schedules. Removing only wake lateness puts it at 995.863 ms.
Removing only the restoration interval puts it at 993.423 ms. These
are separate calculations. The earliest client can change and a
timely attempt does not guarantee a timely waiter.

Each cell below is one launch, with elapsed, server CPU and client CPU
in ms followed by peak server RSS in KiB.

| Watches | Ordinary | Worker clocks | Worker and client clocks |
| ---: | --- | --- | --- |
| 1 | 991.351 / 38.3 / 54.0 / 2668 | 992.306 / 56.9 / 52.0 / 2756 | 997.244 / 44.1 / 61.1 / 2744 |
| 2 | 995.759 / 67.3 / 61.9 / 2824 | 996.948 / 67.7 / 72.0 / 2896 | 1005.329 / 64.2 / 87.6 / 2892 |
| 4 | 998.547 / 98.3 / 69.5 / 3116 | 1019.642 / 83.8 / 83.9 / 3164 | 993.320 / 90.5 / 104.8 / 3184 |

## What the clocks mean

The [builder](wake_build.py) applies [worker marks](service_build.py)
to the disposable prefix variant. The [capture](wake_budget.py)
uses the [existing helper](../../../../tests/server/admission/client_runqueue/helper.c)
through the [existing sleep adapter](../../../../tests/server/admission/sleep_return/run.py).
The driver still waits 200 ms before scheduling the waiter.
Only the third arm replaces the incumbents' sleeps, each with
a native absolute 30 ms sleep. The helper reads Linux per-thread
runnable wait on either side of restoring CPython's thread state.
These reads add work. The second holds the interpreter lock.
The counter can report earlier waiting and can be zero. The bracket
includes the counter reads, scheduling and the restoration itself.
Neither its duration nor its difference from thread CPU measures
interpreter lock contention alone.

The [service replay](service.py) pairs each server lifetime with a
sequential initial request and verifies all sequence numbers.
Each marked launch must have 329 requests in nine lifetimes. All 320
pauses per doubly marked launch are checked. Only the first 39 per
incumbent contribute to its final attempt. [Lean](WakeBudget.lean)
checks that the measured head start, requested pauses, wake lateness,
restoration, remaining wrapper time, request phases and other client
time balance exactly. No CPU or scheduler counter is added to elapsed
time. The worker interval includes queueing. Time after preparation
includes output, loopback and client scheduling. Logging can also
affect later exchanges. There is no proof of a time bound or a
throughput comparison.

## Repeat

Use [the native environment](natural_vacancy.md#repeat) and a fresh
output directory with Linux, GIL-enabled CPython, development headers,
a C compiler and working per-thread schedstat. Run commands separately
under the same exclusive timing lock. Add `--reverse` both when
capturing and replaying an independent reverse order. The [tests](test_wake_budget.py)
reject a missing trailing marker, impossible bracket, altered arm
and reversed counters. They accept delayed accounting that exceeds
wall time without charging the delay twice. They cannot detect a
plausible clock shift within the checked intervals.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
python -B -m "$m.prefix_mirror" "$out/plain" --example
python -B -m "$m.wake_build" "$out/marked"
taskset -c 0,1 python -B -m "$m.wake_budget" "$out/first.jsonl.gz" --capture "$out/plain" "$out/marked"
python -B -m "$m.wake_budget" "$d/wake-budget.jsonl.gz"
python -B -m unittest "$m.test_wake_budget" "$m.test_service" "$m.test_split_history" \
  tests.server.admission.client_runqueue.test_native tests.server.admission.client_runqueue.test_report \
  tests.server.admission.resume_delay.test_report tests.server.admission.sleep_return.test_report
```
