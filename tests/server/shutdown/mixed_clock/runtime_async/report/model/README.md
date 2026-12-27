# Can the first line identify writer 2's outcome?

[Reports.tla](Reports.tla) checks one unforced prefix after `draining`.
Writers 1 and 3 remain paused. Assume transport 2 accepted the entire
write. Its final [Check](../../../../../../../src/csharp/HttpResponseBody.cs)
can run before or after cancellation reaches that writer. Assume no
other expiry or failure. Fold lease release into this step and leave
the delay to [ReportAsync](../../../../../../../tests/library/csharp/ShutdownProbe.cs)
unconstrained. Normal close awaits the report. Cancellation can end the
producer wait earlier, as in the [completion model](../../../decision/affinity/completion/model/).

Each writer can print once. Entry, a partial line, LF publication and
return are separate steps. Calls can overlap. Assume intact ASCII lines
in a FIFO pipe without byte interleaving, buffering past return, read-ahead
or competing consumers. A [snapshot](../capture.py) at EOF can see any
proper prefix of the current line. It must count every byte of every
returned print, including LF. The [reader](../../../../../../../conformance/shutdown.py)
either sees a short body and stops or sees all 16 MiB and reads the
first line. Socket delivery varies independently of task success.

With the pinned jar in `TLC_JAR`, run from the root.

```sh
python -B -m tests.server.shutdown.mixed_clock.runtime_async.report.model.check
```

TLC checked 34,734 distinct states. The [runner](check.py) requires six
counterexamples. A full body, 14 queued bytes and `interrupted 3` first
are possible both after a successful check and after a failed one.
A successful check can precede an empty sample. The reader can consume
a line before its print returns. A short body can leave bytes queued.
Removing one byte from a returned ten-byte line breaks the lower bound.

Weak fairness rules out permanent stuttering in this finite prefix.
The model checks event order only. It gives no deadline guarantee,
scheduler timings or diagnosis of the original failure.
