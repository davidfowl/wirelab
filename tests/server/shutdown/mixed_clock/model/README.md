# Does `interrupted 3` tell us how writer 2 finished?

No. [The observer](../../../../../conformance/shutdown.py) checks all 16 MiB
from writer 2 and EOF **before** taking the next line from stdout. Both rows
below can deliver those bytes and give the same unexpected line.

| Order after transport 2 accepts the bytes | Write task 2 | First line |
|---|---|---|
| Check 2, grace expires, cancel 2, delay report 2 | Successful | `interrupted 3` |
| Grace expires, cancel 2, check 2, delay report 2 | Interrupted | `interrupted 3` |

[ResponseDeadline.WriteAsync](../../../../../src/csharp/HttpResponseBody.cs)
checks the token again when the transport returns. Cancellation can change
the outcome at that check. In the same file, `ProduceAsync` can stop waiting
for the producer on cancellation. It still joins an in-flight write before
returning its buffer. Thus [the slot](../../../../../src/csharp/Server.cs)
can close before [ReportAsync](../../../../library/csharp/ShutdownProbe.cs)
prints. Either row still fails the portable test.

**What does result mean?** Here it is the decision at the last check.
The public task may still be pending after the buffer has been released.
The [separate publication model](../decision/model/) and
[live controls](../decision/) distinguish that decision from the time
the caller can observe completion.

## Replay

From the repository root with Java and the pinned `TLC_JAR` set, run

```sh
python -B -m tests.server.shutdown.mixed_clock.model.check
```

[MixedStop.tla](MixedStop.tla) starts with transport 2 successful and its
last check pending. Writers 1 and 3 stay blocked. The bound is three writers,
one grace expiry, at most three FIFO lines and the first client verdict.
`ReadBody` finishes the payload. `Observe` consumes a line after EOF becomes
available and the body is complete. A line may have been waiting in the pipe.
The order of the cancellation callbacks on different workers is unrestricted.

| [Control](../Clock.cs) | Distinct states | Checked result |
|---|---:|---|
| `none` | 252 | Both rows reachable |
| `report` holds lines 1 and 2 behind 3 | 95 | Line 3 first. A successful write 2 remains possible |
| `check` also holds the last check until cancellation | 43 | Line 3 first. Write 2 interrupted |

TLC found no deadlock. Before grace expiry, a closed socket 2 requires
success and exactly one published line, from writer 2. Weak fairness of
`Next` excludes indefinite stuttering during the finite steps to observation.
The [runner](check.py) also requires four counterexamples, both wrong
inferences without gates and one per controlled schedule. It checks the
order of the last check, grace expiry and cancellation in each witness.

This models a conditional prefix. Assume successful TCP delivery through
EOF, atomic output lines, no independent write timeout or I/O failure, and
a timer that eventually runs if the observer is still waiting. Expiry here
means grace cancellation starts. A timestamp inside a callback can come
later. The model neither bounds elapsed time nor identifies which schedule
occurred in [#235](https://github.com/davidfowl/wirelab/issues/235).
