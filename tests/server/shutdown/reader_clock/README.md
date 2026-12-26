# Was the server late, or did we check too late?

In [#277](https://github.com/davidfowl/wirelab/issues/277), the test finished
checking a reader **422.1 ms past its latest estimated deadline**. It
allows 300 ms. This tells us the observation missed by 122.1 ms.
We cannot tell which operation consumed that time.

We reproduced the same diagnostic in two ways. In nine trials we
paused the observer *after* it had the report and EOF. In nine others
we held up the server timer. Every trial failed the original check.
The new timestamps distinguish the two causes in all 18 controls.

## Which reader has which clock?

The [portable observer](../../../../conformance/shutdown.py#L267-L364)
opens three POST requests. The client sends a byte of the first fixed
body, ages it for 1,200 ms and makes progress without renewing its budget.
It pauses a second request inside the trailers and a third in a fixed
body. It then asks the host to stop. The diagram shows the intended
ordering. Setup and scheduling take additional time.

```mermaid
sequenceDiagram
    participant C as Client and observer
    participant A as First reader
    participant B as Second reader
    participant D as Third reader
    C->>A: Begin fixed body
    Note over A: 2,400 ms body budget
    C->>A: Progress after 1,200 ms
    C->>B: Begin trailers
    C->>D: Begin fixed body
    Note over A,D: Stop starts 1,800 ms shared grace
    A-->>C: Body timeout, failed report and EOF
    C->>B: Finish trailers
    B-->>C: 200 and EOF
    C->>D: Send another byte
    D-->>C: Grace expires, failed report and EOF
```

The oldest body clock starts between the client's initial send and
the observer receiving the first `reading` line. Add 2,400 ms to both
ends to bound the deadline. The observer allows 50 ms early and 300 ms
late. Its final sample comes **after** consuming the adapter's `failed`
line and checking the first socket for EOF. It cannot see the instant
the server decided to cancel.

The third reader has a later body deadline. It should reach the shared
grace limit first. For that check, the upper bound is when the observer
received `draining` plus 1,800 ms. A late third reader cannot explain
a missed first deadline.

## Where did the 400 ms go?

[Clock.cs](Clock.cs) wraps the actual .NET timer callback in a
[temporary build](build.py). A cancellation token alone would also
observe other cancellation sources. Each reader receives a number at
body start. The client waits for the first byte acknowledgement before
opening the next socket. The instrumented handler records its own
read or cancellation, both sides of printing the result and the
library's exchange outcome. The catch is the point at which application
code saw cancellation. It can run later than the I/O completed.

The [client](capture.py) uses the original portable schedule and
records sends, receipt of reports and the ends of the socket checks.
After a failure it keeps the other connections paused and collects
remaining host reports within the original stop allowance. Those extra
lines cannot turn a failure into a pass. The [timing classifier](replay.py) uses timestamps and outcomes,
without consulting the control label.

These are two actual trials from round one. Times in milliseconds
are relative to the **latest estimated first deadline**. Negative
means earlier. The cutoff is +300 ms.

| Event | [Observer held](trials.jsonl#L2) | [Server held](trials.jsonl#L3) |
| --- | ---: | ---: |
| Timer wrapper entered | -22.1 | -12.8 |
| Runtime callback invoked | -22.1 | +411.3 |
| Host caught cancellation | +2.8 | +428.9 |
| Observer received failure | +12.4 | +430.5 |
| Observer finished checking EOF | +32.0 | +439.6 |
| Observer returned to deadline check | +432.3 | +439.6 |

* The observer control sleeps for 400 ms after seeing EOF. The
  server has already sent the report and closed its side.
* The server control sleeps for 400 ms between entering the first
  timer wrapper and invoking the real callback. This can also occupy
  a thread needed for other work. We require ordered delivery, the
  matching timeout, the handler's cancellation report and the socket
  check. If another cancellation could have run first, ordering alone
  cannot prove that the callback caused the cancellation.

An independent reviewer rebuilt ace4d20d in a clean archive and ran
one more round. All three unaltered schedules passed. Replay identified
the three observer holds and three server holds. The reviewer also found
that replay accepted impossible timings. It now checks timer order,
the 1,200 ms gap before progress and both rounded success and failure
samples against the observation windows.

The [Lean file](Observation.lean) constructs two histories compatible
with the original displayed offset. It proves what extra bounds suffice
to separate them. The premises include clock agreement, the identity of
the reader and causal order. It does not prove the timestamps accurate,
the scheduler fair or the .NET runtime correct. The original result
has none of the new internal timestamps and remains inconclusive.

## Did the other checks pass?

| CPU placement | [Ordinary build](plain.jsonl) | [Trace build, no hold](trials.jsonl) | Observer holds identified | Server holds identified |
| --- | ---: | ---: | ---: | ---: |
| Observer on 0, server on 1 | 3/3 | 2/3 | 3/3 | 3/3 |
| Both on 0 | 3/3 | 3/3 | 3/3 | 3/3 |
| Both on 0 with a competing task | 3/3 | 3/3 | 3/3 | 3/3 |

All nine ordinary runs and all nine trace runs without a hold passed
the first deadline. In the first trace run the **third** reader missed.
Relative to its upper grace bound, the callback ran at +65.9 ms,
the host caught cancellation at +438.3 ms, and the observer sampled
at +483.9 ms. The trace leaves the work between callback and catch
unresolved.

We retained the [six pilot trials](pilot.jsonl) separately. They ran
on CPU 0, with and without a competing task. Both pairs of controls
were detected. One unaltered schedule passed. In the other, the third
reader's report reached the observer at +258.0 ms and the socket check
ended at +320.8 ms. The final sample was +321.4 ms. The cause of the
delay between report and EOF is unknown. See [#278](https://github.com/davidfowl/wirelab/issues/278).

CPU affinity chooses where a process may run. It does not reserve
the CPU. The trace and ordinary runs were sequential, with uncontrolled
background activity. Instrumentation changes scheduling, wraps the
timer provider and writes a JSON snapshot at shutdown. These counts
cannot estimate a production failure rate.

## Reproduce

The server sources are from a6698479. We used Linux, a four-CPU quota,
.NET SDK 11.0.101 and runtime 11.0.1. The client and server use Linux
monotonic nanoseconds in the same time namespace. Run from the root
with at least two allowed CPUs, `taskset`, Python and Lean 4.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
probe=tests.server.shutdown.reader_clock
python -B -m unittest "$probe.test_replay"
python -B -m "$probe.replay"
lean -DwarningAsError=true tests/server/shutdown/reader_clock/Observation.lean

# Fresh captures use ephemeral loopback ports.
python -B -u -m "$probe.capture" --rounds 3 > /tmp/readers.jsonl
python -B -m "$probe.replay" /tmp/readers.jsonl
dotnet build tests/library/csharp -c Release
python -B -u -m "$probe.capture" --rounds 3 \
  --plain tests/library/csharp/bin/Release/net11.0/Checks.dll > /tmp/plain.jsonl
```

Each row keeps the portable verdict. The trace captures include a
deliberate pair of failures per placement per round. Machine timings
will vary. Replay checks the archived observations. The regular
`verify.sh` gate also compiles the temporary probe so that an obsolete
source pattern fails the build.

The ordinary build also passed the six server profiles, including
all 24 shutdown schedules, 48 request body checks and 3,486 server
handoff checks. The [conformance guide](../../../../conformance/)
explains how to build the remaining adapters. We used ephemeral loopback
ports because the host denied network namespace creation.
