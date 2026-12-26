# What does the shutdown probe cost?

[The first experiment](../) found a third reader whose cancellation
was observed 372.4 ms after the grace callback. Could tracing itself
account for the delay?

**Writing JSON consistently delayed the final stop report. The evidence
does not establish why the reader was late.** In a new run, the handler
caught cancellation after the cutoff, before the host even started the
JSON snapshot. The other three builds cannot tell us what would have
happened in that same process without the instrumentation.

## Measure three different endpoints

The [portable check](../../../../../conformance/shutdown.py#L317-L358)
holds three incomplete requests. The oldest times out on its own body
budget. The second finishes during shutdown. The third must fail when
the shared grace period ends. All connections are local TCP sockets.

The client records when it requests stop and when it receives the host's
`draining` acknowledgement. The 1,800 ms grace period starts between
those observations. Add 1,800 ms to the acknowledgement for an upper
estimate. The portable observer allows another 300 ms. We kept the
50 ms early tolerance and all three original body deadlines.

1. **Cancellation in application code.** The handler catches the failed
   read, verifies that retrying cannot consume the body and prints
   `failed`. The ordinary build exposes only the report.
2. **Third socket EOF.** The client receives the report and checks EOF.
   Our primary measure is the end of that socket check relative to the
   upper estimate. A negative value is possible if the acknowledgement
   arrived after the timer started. The portable test takes its own
   sample just after the socket check.
3. **Stop report.** The observer reads `stopped TimedOut 0` after the
   socket check. The host joins the listener and handler tasks before
   reporting stop. A snapshot here can delay that report and compete
   with the client for CPU. This time also includes transport and
   scheduling delays.

### One miss in the new comparison

[Row 7](compare.jsonl#L7) ran on one shared CPU with a competing task.
The cutoff is +300 ms on this timeline. The host can complete cleanup
and send its report before the client has checked all sockets.

| Observation | Milliseconds from upper estimate |
| --- | ---: |
| Grace callback invoked | −2.2 |
| Host caught cancellation | +430.2 |
| Host began printing the failure | +431.5 |
| Client read the failure report | +440.3 |
| Third socket EOF observed | +485.7 |
| Portable check sampled | +485.8 |
| Client read the final stop report | +781.6 |

The handler was already late when it reported failure. The timestamp
gap from callback to catch is **432.4 ms**. The detailed continuation
probe below ran in other processes. We cannot fill this gap with a
different run's timestamps.

## Compare the same application under four conditions

The [builder](build.py) uses the same `Checks.dll --shutdown` entry point
for every comparison. The [driver](capture.py) runs the same Python
observer on every arm, including the ordinary server.

| Arm | Temporary build | Pass | Setup inconclusive | Grace miss |
| --- | --- | ---: | ---: | ---: |
| Plain | Unchanged library and adapter | 6 | 2 | 0 |
| Wrapper | Wrap only the grace and connection timers | 7 | 1 | 0 |
| Trace | Also record reader and handler stages, skip export | 7 | 1 | 0 |
| Dump | Same binaries as Trace, export JSON before reporting stop | 7 | 0 | 1 |

Each block contains one fresh process per arm. Four blocks rotate the
launch order so each arm has each position once and every ordered pair
appears as neighbours once. We ran this design twice. The observer ran
on CPU 0. The server either ran on CPU 1 or shared CPU 0 with the observer
and an additional runnable process. Affinity does not reserve a CPU.
These placements vary both affinity and competition. Compare arms
**within** each placement.

Four launches took too long to separate the younger body deadline from
grace plus tolerance. The original observer refused to decide. We kept
[rows 1, 5, 8 and 9](compare.jsonl) and omitted only pairs lacking an
endpoint from each calculation. The miss in row 7 has no usable Trace
partner because row 8 lacked deadline separation.

### Paired changes

Subtract the times within each block as labelled. Each cell shows the
median difference in milliseconds, the range and how often the
difference was positive.

| Measure | Change | Separate CPUs | Shared CPU with competition |
| --- | --- | --- | --- |
| EOF relative to grace | Wrapper minus Plain | −0.7 (−2.2 to +1.5), 1/3 | −4.3 (−15.0 to +6.5), 1/2 |
| EOF relative to grace | Trace minus Wrapper | −6.2 (−10.7 to +14.1), 1/4 | +0.8 (−5.8 to +7.4), 1/2 |
| EOF relative to grace | Dump minus Trace | +7.7 (+0.9 to +12.4), 4/4 | −2.7 (−14.6 to +11.3), 1/3 |
| Time from EOF to stop report | Dump minus Trace | +173.2 (+78.3 to +211.9), 4/4 | +312.7 (+249.9 to +478.5), 3/3 |

The last row compares the same pair of binaries with one switch.
It includes the first invocation of the JSON serializer in each new
process. This measures the observed difference in reporting, including
scheduling. It does not isolate pure serialization CPU time. The
timer wrapper changes runtime dispatch and the Trace arm changes report
routing and outcome formatting. These small samples cannot establish
equivalence, a production failure rate or a speed ranking.

## Can we find a known delay?

A [separate build](detail.py) follows the third reader's **last**
transport read after its progress byte. [Detail.cs](Detail.cs) retains
the original ValueTask, cancellation token and one call to GetResult.
It adds a managed callback and a token registration, both of which can
change scheduling. The callback observation bounds transport completion
from above. Neither kernel completion nor time spent on the thread pool
queue is directly observable here.

In four controls we delayed resumption by 400 ms after notification.
The [replay](replay.py) identifies the first late sample without using
the control label. All four crossed between notification and resumption.
The four runs without a hold passed. We kept this smaller diagnostic
host separate from the four-arm comparison.

| Third reader | [No hold](detail.jsonl#L1) | [With hold](detail.jsonl#L2) |
| --- | ---: | ---: |
| Grace timer wrapper entered | −4.6 | +8.5 |
| About to cancel the connection | −2.8 | +38.7 |
| Connection token marker ran | −2.7 | +39.0 |
| Awaiter notification | −2.7 | +42.8 |
| About to invoke continuation | −2.7 | +443.2 |
| GetResult threw | −2.6 | +443.9 |
| Handler caught cancellation | −2.3 | +450.7 |
| Client read failure report | −1.9 | +452.6 |
| Client checked EOF | −1.4 | +453.5 |

A token marker is one callback. It need not run before the read resumes.
Replay declines to locate the crossing if the marker races past
notification, if the body timer also fired, or if the last pending
read cannot be identified.

[Lean](Grace.lean) proves how ordered observations bracket a cutoff.
In the earlier pilot, the longest measured gap was 151.3 ms, but a
later 62.8 ms gap contained the crossing. In the earlier main trial,
both a timely and a late propagation step fit the data. These statements
assume one clock and the same reader. They do not prove the probe's
ordering, the runtime or a cause.

## Did an independent run agree?

A reviewer rebuilt 453f98f0 from a clean archive. [All four holds](review.jsonl)
crossed before resumption again. Only two of four undelayed runs
passed. We kept these separate from the original capture.

* [Different report order](review.jsonl#L1). The second client finished
  sending 453.4 ms before the upper grace estimate. The grace callback
  ran at +15.5 ms. The second handler saw the last trailer at +62.3 ms.
  The observer received the third reader’s failure at +73.8 ms and
  rejected the schedule. It collected the second reader’s completion
  report at +75.2 ms during diagnostic cleanup. Both exchanges were
  recorded as cancelled. The observer never sent the next byte on the
  third socket or checked its EOF. The word `complete` described an
  input body. It could not establish successful response delivery.
* [Late observation of a report](review.jsonl#L4). The timer callback
  ran at +9.3 ms. The connection started cancelling at +234.0 ms and
  the host caught cancellation at +293.0 ms. It started printing at
  +299.968 ms. The observer received the report at +305.317 ms.
  That 5.35 ms interval crossed the cutoff. The earlier 224.7 ms
  gap was larger. These timestamps cannot assign the delay to a
  scheduler, a pipe or either process. EOF was observed at +354.9 ms.

Both misses occurred before the JSON snapshot. Neither provides a
failure rate for an ordinary server. Establishing where time went in
an uninstrumented process remains open.

## Reproduce

The server sources are from a8ad7a75. We used Linux, .NET SDK 11.0.101,
runtime 11.0.1, a shared four-CPU quota and ephemeral loopback ports.
Use at least two allowed CPUs, Python, taskset and Lean 4.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
probe=tests.server.shutdown.reader_clock.grace
python -B -m unittest "$probe.test_replay"
python -B -m "$probe.replay"
python -B -m "$probe.replay" tests/server/shutdown/reader_clock/grace/{compare,review}.jsonl
lean -DwarningAsError=true tests/server/shutdown/reader_clock/grace/Grace.lean

# Repeat locally. Keep both successes and failures.
python -B -u -m "$probe.capture" > /tmp/compare.jsonl
python -B -u -m "$probe.capture" --detail > /tmp/detail.jsonl
python -B -m "$probe.replay" /tmp/compare.jsonl /tmp/detail.jsonl
```

Each record includes the SHA-256 of the adapter and library in that
order. Replay verifies the matrix and timing evidence. Its output
retains portable misses. Passing the archived regression tests means
the stored outcomes reproduced, including the failures.
