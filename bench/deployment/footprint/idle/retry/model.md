# What does a quiet connection hold after a retry?

A GET can succeed while its connection held 8 KiB for the entire preceding
wait. The [Vigil model](../../../../../vigil/models/idle_retry.vigil) checks
the pending receive separately from the eventual result.

Start after a reply, with no unread input. The Linux watch reports readiness
once. A positive receive immediately returns `WouldBlock`. The [candidate](edit.py)
clears the destination and waits again with the same header deadline. Only
then does the test supply the next event.

Each run needs one `parked(0)`, one `report(1)`, one `pending(0)` and one
outcome, in that order. The two destination sizes are bytes. The report
counts a notification, not a byte received.

| Scenario | What follows the retry | Required result | Mistake caught by this case |
| --- | --- | --- | --- |
| 1 | GET on the same connection | `outcome(200)` | Losing the request |
| 2 | Peer EOF | `outcome(0)` | Sending a reply on EOF |
| 3 | Graceful stop | `outcome(1)` | Dispatching again instead of cancelling and draining |

All three cases catch `keep_window`. With `pending(8192)` and an otherwise
correct run, only `empty_wait` fails. The outcome mistakes each fail
`peer_result` in just one case. A GET alone cannot distinguish those paths.

## Replay from the repository root

```sh
vigil/bin/vigil check --no-reduce vigil/models/idle_retry.vigil
vigil/bin/vigil mutants vigil/models/idle_retry.vigil
```

**Model checked** in seven scenarios including four deliberate mistakes,
each with seven states and one final state. One connection, one empty
report, one retry and one terminal event are fixed. No scheduling lag or
channel delay is added. The default 10 s header budget never expires here.

**Connected** to the [six recorded executions](../../../../../vigil/traces/idle_retry.trace)
of the [loopback probe](Report.cs). Each mark uses distinct monotonic
nanoseconds because the judge groups equal times. A trace is saved
only if the GET, EOF or drained shutdown and dispatch counts pass.
The marks cannot establish the cause of the report, events between
samples, total heap use or cancellation racing with arriving bytes.

```sh
vigil/bin/vigil judge vigil/models/idle_retry.vigil vigil/traces/idle_retry.trace --unit ns
```

## Can a connection lose an arbitrary number of bytes?

[IdleRetry.lean](IdleRetry.lean) generalizes the [TLA+ retry window](IdleRetry.tla)
to arbitrarily many arrivals and stale notifications. It follows one
reader until the first successful receive, EOF or cancellation.
A pending kernel report and a remembered ready bit each take one bit
of state regardless of the unread byte count. Arrival adds a positive
number of bytes and makes a kernel report pending. A wakeup can also
occur without any arrival.

- `noLostEdge` says that if the reader parks with bytes still queued,
  a kernel report remains outstanding. If the watch collected that
  report, the reader must check again before sleeping.
- `emptyWait` says that the pending destination has zero bytes at
  every parked state. It says nothing about memory in the shared pool.
- `retainedWindow` gives a schedule with an empty socket and a full
  receive window. The notification rule can still hold in this case.
- `queuedAsleep` gives the opposite counterexample for every positive
  byte count. The destination is empty but an extra consume leaves a
  sleeping reader without a pending report. The [loopback replay](race.py)
  uses 27 bytes.

The two invariants cover finite prefixes for any window size. They
assume a single reader, coherent atomic transitions, delivery represented
by the pending bit and zero unread bytes when a receive would block.
These are safety properties of the model. Eventual delivery and the
behavior of the OS or generated code require separate evidence.

## Can a successful response hide a missed wakeup?

Run the same connection again, changing **when** the GET arrives. The
[barrier](Report.cs) now holds the reader just after a receive would
block. The peer sends the next GET. The barrier observes the watch's
ready bit and all 27 bytes in the socket before letting the reader retry.

```text
                                               ┌→ read → 200
empty wait → stale wake → WouldBlock → queued ─┤
                                               └→ discard report → asleep → test wake → 200
```

The responses alone look identical. In the second run the driver first
observes a **new** pending empty read, one dispatch and the entire GET
still queued. Only then does it inject another wake. The [Vigil rule](../../../../../vigil/models/idle_race.vigil)
requires an answer without that intervention. It also requires the
barrier observation, so an ordinary successful GET cannot stand in for
this schedule.

**Model checked.** One reader, one peer and one fresh notification.
The barrier fixes arrival before rearm. The normal case reached five
states and the deliberate late consume reached six, each with one final
state. No scheduling or message delay is added. A zero-duration check
models testing the remembered bit at rearm. It imposes no wall-clock
response deadline. The 5 s guard belongs to the test harness.

**Connected.** The [sixteen traces](../../../../../vigil/traces/idle_race.trace)
come from the [shared wait](common/edit.py) and its altered counterpart.
Each uses a separately instrumented .NET 11 library on Linux loopback.
All 16 got 200. Vigil rejected the eight rescued executions on
`unaided`. Its test also rejects an incomplete recording that omits
`queued`. This is one schedule selected by the [TLC counterexample](IdleRetry.tla).
It cannot establish how long the reader would wait without help, or
whether an unobserved execution could stall elsewhere.

```sh
vigil/bin/vigil check vigil/models/idle_race.vigil --no-reduce
vigil/bin/vigil mutants vigil/models/idle_race.vigil
vigil/bin/vigil judge vigil/models/idle_race.vigil vigil/traces/idle_race.trace --unit ns
```
