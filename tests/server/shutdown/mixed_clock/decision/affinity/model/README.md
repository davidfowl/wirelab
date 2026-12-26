# Was the first complete report already queued?

[Snapshot.tla](Snapshot.tla) checks the first report after the client
reads writer 2's entire reply through EOF. Readers 1 and 3 stay paused.
The [driver](../capture.py) samples Linux `FIONREAD` before
[`mixed_report`](../../../../../../../conformance/shutdown.py#L98-L107)
consumes a line. If the count covers the **observed line including LF**,
all its bytes were already queued at the sample.

[MixedClock.Report](../../../Clock.cs#L47-L63) prints each outcome once.
The model explores all six report orders, allowing either outcome for
writer 2 and interruptions for 1 and 3. Each `Emit` adds one byte. A
report joins the complete FIFO only at LF. `Sample` records the unread
count and retains the complete lines separately for TLC to check.
`Observe` records the FIFO head and ends the trace. It combines the
[byte reads](../../../../../../../conformance/shutdown.py#L72-L85) since
one reader can wait for the rest of a fragmented line without changing
which report comes first.

## Reproduce

From the repository root with the pinned TLC jar, run

```sh
source env.sh
python -B -m tests.server.shutdown.mixed_clock.decision.affinity.model.check
```

TLC visited 20,044 distinct states. The [runner](check.py) requires four
counterexamples. Two start with an empty snapshot and a successful
writer 2. One observes `written 2` first and the other `interrupted 3`.
The other two break the inference.

| Changed assumption | Counterexample |
| --- | --- |
| Exclude LF | Nine bytes spell `written 2`. The tenth byte arrives later. |
| Allow another consumer | Of 23 bytes queued, a second reader removes a 14-byte interruption. The remaining nine bytes still need LF. |

Assume an instantaneous count on an unbuffered FIFO with one reader,
no lost bytes, one LF per ASCII line and no interleaving within a line.
No unrelated bytes precede the reports. Weak fairness excludes endless
stuttering while these finite steps can advance. The check abstracts
away printing and scheduling delays. It cannot place publication at
socket EOF, identify the task outcome from an empty sample or explain
the historical [#235](https://github.com/davidfowl/wirelab/issues/235)
failure. The [Lean proof](../Queued.lean) gives the general prefix rule.
