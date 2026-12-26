# Can EOF arrive before the public write task finishes?

Yes. In [SendAsync](../../../../../../src/csharp/HttpResponseBody.cs),
the `finally` block clears `busy` and signals the worker waiting for the
buffer. Cancellation can release the producer wait. The worker can then
close the connection before the public task publishes its result.
The [earlier model](../../model/) combined these events.

[Decision.tla](Decision.tla) separates socket success, the last
`ResponseDeadline.Check`, [Decision.Leave](../Decision.cs), buffer release,
task completion and the report. All four [controls](../capture.py) hold
report 2 behind `interrupted 3`. All witnesses below include the full
16 MiB payload, EOF and that unexpected first line.

| Control | Distinct states | Task at callback | Final check | Task at first line in one witness |
|---|---:|---|---|---|
| `check` waits for both sample and token | 45 | Pending | Failed | Interrupted |
| `commit` waits after success for sample | 186 | Pending | Passed | Written |
| `report` holds only the line | 239 | Written | Passed | Written |
| `lease` waits after release for client acknowledgment | 169 | Pending | Passed | Pending |

The first two rows have opposite outcomes despite identical client evidence
and callback status. The final check recorded in the joined trace determines
the task outcome here. A missing mark at sample time is inconclusive.
TLC also reached two schedules in `report` alone. In one, the callback
ran between a successful check and its mark. In the other, the observer
read the first line before task completion, just as in `lease`.

## Replay

From the repository root with Java and the pinned `TLC_JAR` available, run

```sh
python -B -m tests.server.shutdown.mixed_clock.decision.model.check
```

The [runner](check.py) checks invariants, deadlock and eventual observation
and reporting in each mode. It requires six counterexamples to assertions
denying the schedules above and checks the event orders in each trace.

The bound is one stop, one expiry, one callback sample, one token delivery
and two ordered report lines. Reader 1 stays paused and cannot report
first. Writer 3 stays blocked until expiry. Assume successful transport 2
before expiry, eventual delivery through EOF, atomic lines, and no other
timeout or failure. Cancellation may reach writer 2 before or after the
callback sample. It can still win before the check in `commit` or `lease`.
Weak fairness of `Next` excludes endless stuttering in these finite,
one-way steps. This supplies no wall-clock bound or diagnosis of
[#235](https://github.com/davidfowl/wirelab/issues/235).
