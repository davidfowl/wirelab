# When can a paused writer leave its slot?

[PausedExit.tla](PausedExit.tla) follows writer 1 after the other two
reports. Assume a pending transport write interrupted by the host token.
[RunSessionAsync](../../../../../../../../../../../src/csharp/Application.cs)
registers the callback. [Paused.Forward](../Paused.cs) marks entry and
the call to `lifetime.Cancel()`. Its return and the [transport await
exit](../../../../../../../Clock.cs) can be observed in either order.

After the transport return marker, [SendAsync](../../../../../../../../../../../src/csharp/HttpResponseBody.cs)
releases the buffer lease. The cancelled producer can finish disposal
independently of the report continuation. [Serve](../../../../../../../../../../../src/csharp/Server.cs)
closes the socket before slot release. The listener waits for the slots.
[ShutdownProbe.Run](../../../../../../../../../../library/csharp/ShutdownProbe.cs)
also joins the reports before printing the stop line.

Run from the root with the pinned TLC jar in `TLC_JAR`.

```sh
python -B -m tests.server.shutdown.mixed_clock.decision.affinity.completion.runtime.stop.exit.model.check
```

TLC explored 1,373 distinct states. The [checker](check.py) requires
seven counterexamples.

* The [portable](../../../../../../../../../../../conformance/shutdown.py)
  2,000 ms cut can fall after callback entry but before forwarding, or
  after both socket close and receipt of `interrupted 1` but before slot
  release. Both leave the stop print late.
* Either cancellation return or transport exit can come first. The
  report can precede disposal, or the listener result can precede the
  report.
* Bypassing the join permits printing stop before `interrupted 1`.

Events occur once. Weak fairness of the combined step excludes perpetual
stalling. The model allows schedules consistent with these dependencies
and omits runtime scheduling, registration disposal details, clock costs
and failures of the control pipe. It checks ordering only. [Lean](../Exit.lean)
partitions measured time. Neither explains a historical timeout.
