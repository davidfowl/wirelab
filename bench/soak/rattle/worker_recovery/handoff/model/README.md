# Does a free slot mean a worker can accept?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Model](Handoff.tla) · [Probe](../trace.patch)

A worker gives back its slot before it enters `release_kept`.
Another worker can take the next connection during that call.
Even if a new connection arrives between the two timestamps for a
retiring worker, that observation alone cannot tell us whether the
allocator was running.

## What the probe observes

The model follows two ordinary workers on the private listener in
[Worker::run at cdbdca5e](https://github.com/davidfowl/wirelab/blob/cdbdca5e/src/rattle/src/shutdown.rs#L247-L291)
with the diagnostic patch applied. Each worker starts with an admitted
connection that has delivered a full buffered body. The [Lean check](../../targeted/Retire.lean)
covers the condition for making one call on normal retirement.

| Action | Implementation |
| --- | --- |
| Leave | After `state.retire`, `door.clear` and dropping the address lease, [Door::leave](https://github.com/davidfowl/wirelab/blob/cdbdca5e/src/rattle/src/phase.rs#L416-L431) decrements the number of slots taken. |
| Retire | The probe takes the `retired` timestamp after leaving the door. |
| Call, Return | Only the targeted mode calls `release_kept`. Scheduling can pause the worker on either side of the call. |
| Finish | The `finished` timestamp ends the observation window. The worker still has to write its log line and return to the loop. |
| Connect, Accept | The client attempts the first replacement connection. One worker reaches `accepted_at` after accept and socket duplication. |
| Enter | [Door::enter](https://github.com/davidfowl/wirelab/blob/cdbdca5e/src/rattle/src/phase.rs#L389-L414) takes a slot on its uncontended path. |

TLC checks that every occupied slot belongs to an old or newly admitted
connection. The number of workers between markers cannot exceed the
number of free slots. In the model, workers inside the call are a subset
of those between markers. Equal clock readings in a trace cannot order
simultaneous observations.

## Reproduce

From the repository root, set `TLC_JAR` to the pinned TLC 2.19 jar and run

```sh
python -B bench/soak/rattle/worker_recovery/handoff/model/check.py
```

TLC visited 48 distinct states for retirement alone and 108 for targeted
cleanup. With weak fairness of the combined step, both old workers
finish and the replacement gains admission. Each step advances this
finite schedule, so under that assumption it cannot stall forever.
The runner also requires these counterexamples.

| Claim rejected | Witness |
| --- | --- |
| The markers identify exactly the workers inside the call | One worker pauses after `retired`. Both modes allow this, even the mode without an allocator call. |
| Two free slots rule out both workers cleaning while the client waits | Each worker leaves, takes its first timestamp and starts cleanup before either returns. |
| Cleanup prevents every acceptance | One worker finishes and accepts while the other is in the call. |
| Progress holds without fairness | TLC finds a stuttering execution. |

The model allows the replacement attempt at any point. It assumes
successful socket operations and address admission, no stop, no other
contenders and one slot per modeled worker. It omits the extra worker,
other acceptors, retries, request handling after admission and clock
durations. A model trace describes a possible ordering in this
projection. It cannot establish an observed delay, explain an EOF,
bound memory or prove progress of the native executable.
