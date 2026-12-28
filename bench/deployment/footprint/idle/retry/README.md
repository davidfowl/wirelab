# Can a quiet socket go back to an empty read?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Commands](commands.md) · [Vigil and Lean](model.md) · [Compiled check](verification.md) · [Idle measurements](quiet/)

**Yes, even after the watch reports readiness.** The Linux watch can
signal that a connection is ready without any bytes left to receive.
If the next receive would block, the [shipping reader](https://github.com/davidfowl/wirelab/blob/90329ad4/src/csharp/Wire.cs#L60-L114)
can wait with an 8 KiB destination. All its HTTP responses can still
be correct.

## Which wait owns the memory?

A persistent connection has sent a complete reply and has no bytes
left in its input window. RFC 9112 §9.3 allows the next request on the
same connection. Releasing unused storage is a local target. The
[watch contract](../../../../../spec/CONNECTIONS.md) requires that no
request be forgotten.

```text
                             data       → serve the next request
zero-byte wait → report → receive once  → EOF ends the connection
                             WouldBlock → stock awaits a positive receive
                                        → retry returns to an empty wait
```

In the [experiment](edit.py), ReadReady consumes the earlier report
**before** trying the nonblocking receive. It clears its destination in
a finally block. If the receive would block, Fill goes back to the empty
read with the same idle slot, deadline and token. As in stock, a pending
empty read returns the input, split-line and output leases. An immediately
completed read can keep them for use. There is no extra socket poll
on the ordinary data path. Active requests, portable streams and the
separate read on idle retirement keep their existing behavior.

## Can we tell these apart from a client?

The [recorder](Report.cs) warms one real loopback connection with a
GET. It waits for a pending empty receive, calls the watch's Report
and Execute without sending bytes, and inspects the next pending
operation on the same reader. Only then does it send the next GET,
half-close the client or stop the server.

| Measured JIT library | Window after the report | Reuse | Peer EOF | Graceful stop |
| --- | ---: | --- | --- | --- |
| Stock | 8,192 B | 200 | No further response | Drained |
| Retry | 0 B | 200 | No further response | Drained |

The [six traces](../../../../../spec/vigil/traces/idle_retry.trace) use three
fresh processes per build. The recorder checks the body and dispatch
counts. Vigil checks the destination and outcome independently. The
stock traces miss only the empty destination target. The report was
injected. This demonstrates one way to reach a positive wait. It
cannot identify what caused the [earlier natural observations](../duration/).

In the [unforced census](quiet/), ten fresh retry launches with 1,000
clients each showed zero nonempty destinations after each of three GET
sweeps. Removing the empty wait left all 2,000 control connections
holding arrays after each sweep. All 36,000 GETs passed. These are
samples of pending operations. Pool retention and whole-process
memory need separate measurements.

## What if a real GET arrives before the next wait?

[IdleRetry.tla](IdleRetry.tla) starts with a stale wakeup and adds one
GET, EOF or graceful stop. The event may arrive before the receive,
between the receive and rearming, or during the next wait. If the watch
collects an event while nobody waits, the ready bit must survive until
the next attempt. An edge-triggered watch need not send another report
for the same bytes.

The model treats a positive receive as atomic. It collapses an already
ready empty read and the subsequent attempt into one retry. It assumes
one reader, one pending event at most, and weak fairness of arrival,
collection and reader steps. It has no clock or scheduling bound. Stop
and new data are alternatives here. It does not cover both racing, an
arbitrary stream of notifications or multiple simultaneous clients.
The [existing watch model](../../../../../tla/SocketWatch.tla) addresses
competition among connections.

TLC checked 33 distinct states. It rejected five deliberate changes.
A full pending destination violates Empty. Treating WouldBlock as
EOF violates Answer. Missing a stop deadlocks the reader. Spinning
on retry violates progress. Clearing the report too late violates
Remembered in six states.

The [compiled replay](race.py) turns that six-state counterexample
into a regression. Both disposable builds pause after WouldBlock.
The test sends a 27-byte GET and waits for the real watch to set the
ready bit. Only the altered build clears it without another receive.

| Eight launches per build | First observation after the barrier | Result |
| --- | --- | --- |
| Retry | GET completed without intervention | 8/8 got 200 |
| Deliberately clear late | Reader asleep with all 27 bytes queued | 8/8 needed a test wakeup to finish the check |

The recorder requires the altered build to have a new pending operation,
all 27 bytes queued and only the first handler call. A timeout cannot
satisfy that check. It then injects one more report to let the GET
finish. This establishes the observed state, with no claim about how
long the socket would otherwise have waited. [Vigil now judges the
intervention](model.md#can-a-successful-response-hide-a-missed-wakeup)
separately from the reply.

## What else ran?

Both .NET 11 Native AOT hosts passed 535 EOF cases and 45 field and
reuse GETs each. Both managed inputs passed [20 groups](../session/check.py)
including deadlines, body and response lifetimes, retirement, stream
handoffs and the Linux watch. Both passed the parked schedules and
16 concurrent handlers. The four-slot control timed out as expected.
The pinned test project emitted 20 CS8632 annotation warnings.

## Does the retry have a cost?

**Keep the shipping reader.** In [eight JIT snapshots](heap/), Fill
grew from 104 to 128 bytes. That added 24,000 bytes across 1,000
peers at a quiet observation. The Native AOT experiment
also failed both CPU and memory targets. The [follow-up](reload/)
changes how the stream is carried across the wait. The [third
build](common/) puts both transports through one readiness await.

[The paced comparison](trials.jsonl) checked 2,156,000 GETs. Each of
22 launches had 1,000 senders, 1,024 slots, one warmup, 96 waves
50 ms apart and one final reuse sweep. All 2,112 wave decisions agreed
with Lean. There were no throttled periods during the groups.

| Median over six ordinary launches | Stock | Retry | Identical stock repeat |
| --- | ---: | ---: | ---: |
| End PSS, MiB | 15.74 | 18.01 | 16.47 |
| Empty PSS, MiB | 16.10 | 18.04 | 16.53 |
| Server CPU, µs/paced GET | 13.35 | 13.55 | 13.34 |
| Server CPU with setup, µs/GET | 15.50 | 15.06 | 14.74 |
| Driver CPU, µs/paced GET | 18.98 | 18.27 | 18.64 |
| GET/s at this pace | 20,127 | 20,129.5 | 20,136 |
| Dispatch p99, ms | 24.28 | 24.15 | 36.57 |
| Exchange p99, ms | 20.31 | 24.30 | 28.38 |
| Scheduled p99, ms | 62.09 | 125.62 | 84.07 |
| Total late waves | 12/576 | 25/576 | 25/576 |

Each round used one of the six launch orders. Relative to the mean
of both controls within a round, median paced server CPU rose 7.86%
and end PSS rose 10.51%. Retry beat both on end memory only once.
Including setup, CPU rose 2.00%. Memory after drain rose 10.32% and
beat both controls twice. The targets require nonincreasing paired
CPU and lower memory in all six rounds. Control CPU spread reached
18.89%. These numbers are noisy. Scheduled latency includes the
client's dispatch delay and lateness inherited from previous waves.

Four separate diagnostic launches allocated 409.79 and 409.70 B per
paced GET on stock versus 418.37 and 417.90 on retry. Collected heap
estimates with peers remained between 3.018 and 3.048 MiB. These
Native AOT counts cannot attribute individual allocations to JIT frames.

## Independent replay

In a clean export of [50fb9379](https://github.com/davidfowl/wirelab/commit/50fb9379),
`admission_gap_reviewer` reproduced both sets of quiet, frame and
paced results, including all four memory misses, and checked both
measured DLLs against the compiled assertions. The reviewer also
replayed the Lean proofs, 33-state TLC check, deliberate mistakes
and both sets of six Vigil traces. This replay used the existing
binaries and measurements. It did not repeat the traffic. The stock
duration result in the two reports comes from one historical capture.
