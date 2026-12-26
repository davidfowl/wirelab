# Can the launcher's queue drain before all slots attempt accept?

[Issue #234](https://github.com/davidfowl/wirelab/issues/234) · [Deferred publication](../)

## Expected behavior before running

Keep the [local capacity assertion](../../../../../../../../tests/server/simulation/ListenerSchedules.cs#L39-L66).
After successful registration and publication with no stop, draining
the scripted context must expose one first accept attempt per slot.
A synchronous retry still counts as one attempt before clock advance.
The launcher's context must own all work that the drain needs. Do
not wait for the thread pool or weaken the assertion.

With .NET 11 runtime async, compare the shipped stored launch task
and a temporary owner yielding once to the captured context before
releasing followers. Both must pass the same 1,000 listener schedules.
As a control remove context capture on the owner yield and check where
publication actually runs. Preserve the historical failures. A lucky
pool turn could mask an off-context continuation. Separate the evidence
of scheduler ownership from simulated capacity and live latency.
