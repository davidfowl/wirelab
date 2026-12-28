# Can we change servers without losing the first GET?

[The earlier rollout](../../../../bench/rollout/first_request/) showed a
gap between a successful client send and admission by the server. A
supervisor can close that gap for some clients by changing when it
stops the old generation. It must pay for the extra time and keep
the old generation available.

[The C# library](../../../../src/csharp/Http11/README.md#give-existing-clients-time-before-shutdown)
now accepts two signals on a borrowed listener. Preparation tells A to
give up pending accepts. Actual stop closes request admission and starts
the ordinary grace timer. The host can send stop directly, or a separate
preparation timer will do so if A still has work. The [contract](../../../../spec/ACTIVATION.md#preparing-a-borrowed-c-listener)
covers buffered, projected and streaming handlers, racing accepts and listener ownership.

## Keep both original connections

```mermaid
sequenceDiagram
    participant X as First client
    participant A as Old listener
    participant H as Host
    participant B as Replacement
    participant Y as Queued client
    X->>A: GET without final blank line
    Y->>H: Connect and send GET
    H->>A: Stop accepting
    H->>B: Start on the same listening socket
    B->>Y: 200 B and EOF
    X->>A: Complete the head
    A->>X: 200 A and EOF
```

[Program.cs](Program.cs) gives A one slot. The completed handshake
is visible in the queue before launch. The queue then empties while
the first client keeps its head incomplete. We put the second client
in the queue before signalling A. **B must reply before the first client
finishes sending.** A returns when its last peer finishes. With direct
stop, A instead closes the partial head without a handler call. In both
cases B must answer the queued client once.

### Does this work across processes?

[The Linux supervisor](process.py) passes the same nonblocking listening
socket to [two processes](Child.cs) built from the same sources. It
observes the accept queue rise to one, fall to zero with A as the only
active listener, then rise to one again. A and B have one slot each.
The second client never reconnects. The checks run all three handler shapes.

| Schedule | First client on A | Queued client for B |
| --- | --- | --- |
| Direct stop | No handler, no reply | B answers after A exits |
| Preparation expires with an incomplete head | No handler, no reply | B answers after A exits |
| Overlap | Complete the GET only after B answers. Verify A's reply and server EOF before the client closes. | B answers while A holds the incomplete head |

All nine schedules passed. [Vigil](../../../../spec/vigil/partial_handover.vigil)
checks the order recorded in the three overlap runs. In the model,
taking the queued GET on A or dropping its original peer breaks the rule.
On live sockets the driver checks the generation in each reply before
recording it. It also checks EOF and handler counts. The expiry case
checks eventual retirement and queue survival. It would also pass an early close. The clock
tests below check when expiry is allowed. Neither set establishes a
wall-clock bound on delivery.

### Can a listener drain after a refused upload?

Yes. [Projected.cs](Projected.cs) starts A with an incomplete POST.
B serves the queued GET first. A then sees the end of the head, grants
100 Continue and starts draining. Its three-byte reservation uses the
entire shared budget. B must return 503 before inviting a second body.
A receives its upload and answers with its selected field. Both listeners
report `Drained`. The shared counters report two completed exchanges and
one overload. The three bytes must be available again.

### Can a different implementation take over the same queue?

[plans.py](plans.py) runs all nine ordered pairs. Each process serves
one connection at a time with its public endpoint API.

| What the client does | Required observation |
|---|---|
| Start a three-byte buffered POST and withhold the body | A sends 100 and keeps its single slot |
| Queue a GET, prepare A, then start B | The same GET socket receives `n:ok` from B |
| Offer four bytes to B with Expect | 413 first, no handler call |
| Stream three bytes to B | `n:xyz` from the streaming handler |
| Ask A to stop, then send its missing body | `o:abc` from A, followed by a drained report |

The driver checks framing, EOF and dispatch counts. It submits each run
to [Vigil](../../../../spec/vigil/plan_handover.vigil) using consecutive
ticks for observation order. These ticks do not measure elapsed time.
The model includes wrong-generation, extra-grant and early-drain controls.
[Plans.cs](Plans.cs) separately checks the [shared-plan limit](../../../../spec/ACTIVATION.md#what-happens-to-an-endpoint-limit-during-replacement)
within one C# process.

After building the C# project below, run from the repository root on Linux.

```sh
(cd tests/server/shutdown/handover/blood && mkdir -p bin && blood build -o bin/host)
(cd src/rattle && bazel build :activation)
(cd vigil && blood build -o bin/vigil)
python -B -u -m tests.server.shutdown.handover.plans
```

### What if A has another slot?

We also keep one of two slots busy in a handler, signal preparation,
then connect another client. The original worker must finish and its
spare slot must leave the queue for B. This checks a client arriving
after the signal. It cannot place a timestamp on an outstanding
accept that raced the signal.

The pipeline case sends another GET behind an admitted handler,
signals actual stop and releases the handler. Only the first request
may run. A client that sends no bytes at all must be released on
preparation expiry. See the [Go comparison](../../../../docs/ARCHITECTURE.md#changing-versions-on-a-borrowed-listener).

## Which deadline cancels the handler?

[Timing.cs](Timing.cs) uses the library's configurable clock. At time
zero, signal preparation for 40 ms with 100 ms of ordinary grace.
Hold an admitted handler. Its cancellation token must still be live
one clock tick before the deadline and cancelled at the deadline.

| Explicit stop | Shutdown begins | Handler cancelled |
| --- | ---: | ---: |
| None | 40 ms | 140 ms |
| 20 ms | 20 ms | 120 ms |
| 60 ms | 40 ms | 140 ms |

Repeated signals cannot extend either period. The same checks cover
early exit without clients, setup failure and cancellation before
launch. A clock that throws while arming preparation must report the
exception and trigger ordinary stop. Running the new test on the
[earlier Server.cs](https://github.com/davidfowl/wirelab/blob/0c30a37e/src/csharp/Server.cs)
timed out in `RefusedTimer`. The [revised implementation](https://github.com/davidfowl/wirelab/blob/25db35d2/src/csharp/Server.cs)
passed. A clock that refuses to arm grace must cancel the handler and
report the error on the listener task.
The [TLA+ model](model/) separates timer eligibility from callback
delivery and checks what happens on either side of admission.

### What if the preparation timer wakes early?

At 10 ms, [the manual clock](../../../library/csharp/ManualClock.cs)
can deliver the 40 ms callback without advancing to its due time. On
[823f9c94](https://github.com/davidfowl/wirelab/blob/823f9c94/src/csharp/Server.cs)
this started grace 30 ms early. The held handler was already cancelled
at the check one tick before 140 ms. With the fix the listener requests
the remaining 30 ms. The test also repeats the explicit stop at 20 ms
and requires the handler to be cancelled at 120 ms.

A second test catches the failure even without a handler in flight.
[FinishPreparedHead](Program.cs) leaves a GET one blank line short,
delivers the timer callback one 100 ns tick before expiry, then sends
the blank line on the same socket. The old listener lost the request.
The new listener returns one complete 200 response and EOF. The manual
clock stays put through admission. Real scheduling can still delay a GET
past the stop signal.

In six failure cases the clock either throws or returns false when
arming preparation, rearming it, or starting grace. During the rearm
test the server must close its sending side first, then finish the
RFC 9112 §9.6 drain when the silent peer closes.
The listener task must report the clock failure. A test that waited for
listener exit before closing the peer timed out because its manual clock
never advanced through the separate drain timeout.

[Lean](../../writer_pressure/mixed/Grace.lean) checks the shared rearm
calculation for arbitrary elapsed ticks. The [TLA+ model](model/) checks
early preparation and grace callbacks as separate transitions. Neither
proves the .NET timer implementation or measures delivery lag.

## Compare immediate stop with 25 ms of preparation

The measurement uses the buffered handler and a new listener invocation
per trial in the same process. The client waits for its connection to
leave the queue, writes one complete GET and immediately signals either
preparation or ordinary stop. No request is retried. Each series contains
32 pairs with alternating order. Both arms have one slot, five seconds
of grace and the same 100 ms limit for draining late peer bytes.
Only the experiment selects 25 ms. The host supplies the interval.

| Series | Replies with direct stop | Replies with preparation | Median completion with direct stop | Median completion with preparation |
| --- | ---: | ---: | ---: | ---: |
| [Peer stays open](held.csv) | 2/32 | 31/32 | 1.81 ms | 104.73 ms |
| [Peer closes at EOF](closed.csv) | 6/32 | 32/32 | 0.62 ms | 1.34 ms |
| [Peer closes at EOF, revised](closed-repeat.csv) | 1/32 | 31/32 | 2.15 ms | 2.44 ms |
| [Peer stays open, revised](held-repeat.csv) | 8/32 | 32/32 | 3.52 ms | 103.86 ms |
| [Peer closes at EOF, quiet](closed-quiet.csv) | 0/32 | 32/32 | 0.70 ms | 0.56 ms |
| [Peer stays open, quiet](held-quiet.csv) | 1/32 | 32/32 | 1.37 ms | 101.51 ms |

`send_to_signal_us` measures the caller's gap after writing.
`signal_to_read_us` ends after the full client read, including closure.
`signal_to_exit_us` ends when the caller has observed both the client
outcome and the listener task completing. This is the completion column
above. It includes client and scheduler delays. A fast close with no
reply is a failure even when it lowers the median.

The held client waits until the listener returns to dispose its socket.
That can consume the full late-byte drain on successful replies. The
slowest prepared completion in the first series took 1,245 ms. Keep the
two missing prepared replies too. Both had zero handler calls. No
elapsed limit on real scheduling follows from the timer values.

The first two files use the library at 0c30a37e. The other four use the
library at 25db35d2, including the check before rearming an accept and
the timer failure fallback. The quiet runs used the harness at 35e54d6a
after our other checks and builds had finished. The first four series
shared a four-CPU Linux quota with builds and other checks. Nothing
pinned the client, server or background work to a CPU. We used .NET SDK
11.0.101, runtime 11.0.1 and two logical processors reported to .NET.
We used ephemeral loopback ports because namespace
creation was unavailable. These narrow races do not measure sustained
availability, CPU cost, throughput or a production error rate.

## Run from the repository root

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
dir=tests/server/shutdown/handover
dotnet run --project "$dir" -c Release
python -u -m tests.server.shutdown.handover.process
python -B "$dir/model/check.py"
dotnet "$dir/bin/Release/net11.0/Handover.dll" --measure
dotnet "$dir/bin/Release/net11.0/Handover.dll" --measure --hold-open
```

Each measurement runs the deterministic checks first and writes CSV
starting at the `pair` header. The checks require admission and closure
outcomes. The win count can vary with scheduling. Deployment qualification
still needs sustained traffic between the intended versions, bounded
overlap resources and the application's own outcome records.
