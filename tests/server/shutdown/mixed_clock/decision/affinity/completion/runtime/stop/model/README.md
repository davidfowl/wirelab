# What does a late stop observation establish?

[StopLine.tla](StopLine.tla) models one mixed expiry with the expected
writer lines. In [ShutdownProbe.Run](../../../../../../../../../library/csharp/ShutdownProbe.cs),
`result` is the host resuming after `await listener`. The last writer LF
and this result can occur in either order. `reportsDone` groups completion
of all three `ReportAsync` tasks. The host joins them before the
[diagnostic dumps](../capture.py) and the stop `Console.WriteLine`.
Assume the stop LF becomes available during that call.

After the last writer line, [schedule](../../../../../../../../../../conformance/shutdown.py)
calls `control_line`. The [observer](../capture.py) records receipt after
the LF and may pause before returning. Only then does the driver sample
elapsed time. `Cut` freezes events through the 2,000 ms allowance. A timely
elapsed sample requires prior listener result, joins, dumps and receipt.
The elapsed verdict remains binding in every case.

Run from the root with the pinned jar in `TLC_JAR`.

```sh
python -B -m tests.server.shutdown.mixed_clock.decision.affinity.completion.runtime.stop.model.check
```

TLC explored 620 distinct states. The [runner](check.py) requires six
counterexamples.

* A late sample follows an on-time result, write return and receipt when
  the observer returns late. It also permits a late result despite an
  on-time read start. A third trace puts the cut between dump and write.
* Either receipt or write return can come first. Both follow LF delivery,
  as assumed by [Report.lean](../Report.lean).
* Bypassing the report join permits the host to start writing with
  report tasks still incomplete. The last writer LF alone is insufficient.

Weak fairness of the combined `Step` suffices because every event
occurs once. Assume one FIFO reader, successful finite I/O and no process
kill. The cut represents ordering only. The model omits durations,
scheduler accounting, earlier protocol checks and restart. It cannot
identify why a historical observation was late.
