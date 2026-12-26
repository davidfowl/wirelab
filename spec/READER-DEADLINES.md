# Does one slow upload get to stop the others?

Three requests are already in their handlers when the host stops accepting work. Each handler has read one byte. Reader 1 has only 1,200 ms left to finish its body. Readers 2 and 3 have about 2,400 ms. The host gives everyone 1,800 ms to drain.

At 1,500 ms after stop, reader 2 supplies its last byte. **It is still entitled to finish.** A server that cancels every read at the first timeout would answer correctly in every single-reader test of that rule.

```mermaid
sequenceDiagram
    participant A as Reader 1
    participant H as Server
    participant B as Reader 2
    participant C as Reader 3
    A->>H: Start body
    Note over A,H: 1200 ms elapse
    A->>H: Partial progress
    B->>H: Start body
    C->>H: Start body
    Note over H: Stop admission. Start one 1800 ms grace period.
    H-->>A: Body deadline. EOF without a response.
    B->>H: Complete body and queue a successor
    H-->>B: 200 done, Connection close, EOF
    C->>H: Partial progress
    H-->>C: Grace expires. EOF without a response.
    Note over H: TimedOut, zero successor calls
```

## Which part comes from HTTP?

[RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8) defines incomplete messages. [§9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3) requires a server to consume the request body or close the connection after responding. [§9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) rules out processing a successor after sending `Connection: close`. None of these sections sets a body timeout, a grace interval or the order in which workers must exit.

Our [shutdown policy](SHUTDOWN.md) closes admission once. For a reader that is still live, measure time from stop and require

```text
elapsed < min(original grace, body limit − time already spent reading)
```

Treat a spent budget as zero. Neither progress nor another reader leaving resets either clock. At equality publication is too late. The model attributes a tie to grace expiry. The socket checks separate the deadlines and leave the exact simultaneous timer race to a controlled clock. A handler attempting to return success after a failed read gets no response onto the wire in these tests.

[Go's Shutdown](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3454-L3484) closes listeners and waits for active work. Its [shutdown test](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L6023-L6089) checks that an in-flight response can finish while a new request is refused. We kept those observations and added a second possible cause for a read to end. Go documents returning a context error when the wait expires. Our host requests cancellation of work still running at expiry. This comparison is from reading the pinned source and test.

## What would distinguish the two implementations?

The same schedule runs with reader 1 waiting for fixed-length content or a partial trailer line. Reader 2 uses the other framing and reader 3 uses the same framing as reader 1.

| Plan | Before the old body deadline | When reader 1 fails | Afterward | Host result |
|---|---|---|---|---|
| Finish | Reader 2 completes | Reader 3 must stay live | Reader 3 completes | Drained |
| Expire | Both younger readers wait | Both must stay live | Reader 2 completes. Reader 3 makes progress and reaches the original grace deadline. | TimedOut |

In both plans reader 1 fails. **Drained describes whether workers exited in time.** It says nothing about the success of every request. After the old failure the observer watches all remaining sockets and the control pipe for 100 ms before completing the next message. The handler reports the trailer count on success and tries to return 200 even after failure. Each success must end with the exact response and EOF on its own socket. Each failure must produce silent EOF there. Successful readers send a pipelined successor whose handler count must remain zero. Each adapter must restart on the same address and serve a fresh request.

The [observer](../conformance/shutdown.py) brackets the body clock start between sending the prefix and receiving the first `reading` event. It brackets the grace clock start between requesting stop and seeing `draining`. We allow 50 ms early and 300 ms late for failure observations. If opening the third connection takes too long, the second reader could run out of body time during the grace observation window. The observer reports an inconclusive run unless even the earliest possible younger deadline falls beyond that window. A missed observation window cannot count as a pass. These are test tolerances. Wall-clock sampling cannot prove the exact instant of cancellation.

## How the checks fit together

| Evidence | What it establishes | Boundary |
|---|---|---|
| [Lean](../lean/ReaderDeadlines.lean) | For any live reader, permission depends on its own history and the common grace. Retiring another reader without spending time preserves permission. No suffix revives an expired reader. | Assumes the [host step laws](../lean/Shutdown.lean), elapsed-time model and valid input. The terminal examples exclude unrelated failures. |
| [TLA+](../tla/README.md#does-the-first-expired-upload-stop-the-other-two) | TLC explores 200 distinct states with three readers, discrete ticks and weak fairness. The earliest expiry at tick 8 must leave two younger readers live in the expire plan. | Dropping `Independent` admits cancellation of all three in 170 states. The model abstracts away scheduling delays and wire bytes. |
| [Temporary C# change](../evidence/check-reader-deadlines.py) | Connecting the other readers' cancellation tokens to the oldest timer passes both single-reader deadline checks. All four concurrent schedules detect early cancellation. | The control changes C# only. The unmodified servers run the same portable schedules. |

None of the proofs binds the model clock to the runtime scheduler. The checks use the [public server adapters](../conformance/README.md#can-one-expired-upload-cancel-its-neighbors) and rely on cooperative handlers.

## What happened on the public listeners?

All 12 staggered schedules passed on Linux with the development adapters. These are milliseconds since stop, recorded by the observer. The two columns for host stop show fixed content first, then trailers.

| Library | Oldest reader failed, range across four runs | Drained | TimedOut |
|---|---:|---:|---:|
| C# .NET 11 | 1,157.8–1,199.2 | 1,385.2 / 1,377.8 | 1,827.6 / 1,853.6 |
| Blood | 1,189.2–1,208.6 | 1,390.7 / 1,397.2 | 1,800.9 / 1,802.2 |
| Native Rattle | 1,192.7–1,236.3 | 1,417.9 / 1,399.2 | 1,802.1 / 1,804.1 |

Each adapter also passed the other 20 shutdown schedules. The wider run found a [separate C# producer failure](https://github.com/davidfowl/wirelab/issues/53). These samples establish the observed ordering on one host. They cannot rank server performance.

## Reproduce

Build the [three shutdown adapters](SHUTDOWN.md#reproduce) first. Run one case with any of them or run the full server gate alone.

```sh
source env.sh
python conformance/run.py --case shutdown.olderTrailers.expire shutdown -- tests/library/blood/checks --shutdown
python conformance/suite.py conformance/project.json --servers-only ".NET 11" Blood "Native Rattle" > ../scratch/servers.json
python evidence/check-reader-deadlines.py
python conformance/check.py --lean
python conformance/check.py --tlc ../scratch/tla2tools.jar
```
