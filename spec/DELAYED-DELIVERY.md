# Can an old GET finish after the client has moved on?

Yes. A timeout tells the caller when it stopped waiting. It cannot recall bytes already accepted by TCP. A fresh request can succeed while an earlier GET is still missing its last header bytes at the peer.

## What did we see on the wire?

The [Linux observer](../conformance#exercise-a-blocked-tcp-write) gives the client a connected socket. The client pipelines a HEAD and eight GETs. Each GET carries a 7,500-byte padding field. With a five-digit port, the batch is 60,455 bytes. The observer verifies every byte that arrives against that image.

```mermaid
sequenceDiagram
    participant C as Client
    participant Q as Local TCP queue
    participant A as Old peer
    participant B as Fresh peer
    C->>Q: Write HEAD and eight GETs
    Q->>A: HEAD and part of GET /0
    Note over Q,A: Peer stops reading. Unsent bytes remain queued.
    C->>C: Timeout or cancellation. Retire connection.
    C->>B: GET /fresh on a new connection
    Note over A,B: Sample old receive queue now
    B-->>C: 204 and close
    Note over C: Adapter exits
    Q->>A: Drain reveals end of GET /0 and part of GET /1
```

The observer samples unsent bytes twice, then closes its own copy of the sending socket. When it receives the complete fresh GET, it records bytes already read plus the unread count on the old socket. After the adapter exits it drains the old socket to EOF. It counts blank lines only after checking the exact bytes of these bodyless requests. The observations cannot pinpoint the arrival time or tell us when any handler ran. Retiring the client means refusing more HTTP work. The Rattle harness clones its inherited descriptor and the original stays open until process exit. Blood closes its retired descriptor on scope exit. The experiment makes no claim about exactly when TCP saw the last close.

| Ten trials per client on Linux 6.18.64 | At the fresh GET | After draining the old stream |
|---|---|---|
| 30 stopped readers | 2,048 bytes, one complete request | 8,096 bytes for C# and Blood or 9,108 for native Rattle, two complete requests |
| 10 caller cancellations in C# | 2,048 bytes, one complete request | 8,096 bytes, two complete requests |
| 30 slow readers | Two complete requests in 29 trials, three in one | Three complete requests in all 30 |

All 70 failed calls delivered zero response callbacks, refused a successor on the old client and sent only GET /fresh on the new connection. In 30 other trials we resumed reading before the deadline. All nine replies reached the application and GET /next succeeded on the original connection.

| Public client | Stopped, elapsed ms | Slow, elapsed ms |
|---|---:|---:|
| [C#](../tests/library/csharp/PipelinePressure.cs) | 611–678 | 610–810 |
| [Blood](../tests/library/blood/pipeline.blood) | 601–605 | 600–604 |
| [Native Rattle](../src/rattle/checks/pipeline.rs) | 605–640 | 603–679 |

The timer was set to 600 ms. Caller cancellation in C# took 613–638 ms. These are rounded ranges for a single local experiment. The test allows scheduling variation. A timer setting alone cannot guarantee a return time. Kernel buffers, timing and close behavior can change how much survives. The portable check requires a proper prefix containing at least the HEAD on failure. Only the separate comparison requires the one-to-two transition.

## What could a server do with those bytes?

We captured one more stopped trace per client and [replayed each prefix](../comparison/boundary/pressure.py) against seven stores. We seeded /0 with `old`, sent the first 2,048 bytes, read the HEAD response and waited for GET /fresh to succeed on a separate connection. Then we ran two orders with the same captured bytes on the old connection.

| Order after GET /fresh | GET /0 returned | Final GET /0 on a separate connection |
|---|---|---|
| Release remaining bytes, read the GET reply, then PUT /0 with `new` | `old` | `new` |
| Finish PUT /0 with `new`, then release remaining bytes and read the GET reply | `new` | `new` |

All 42 replays agreed across Kestrel, Go, Node, nginx and the three project servers. The replay introduces an independent PUT to make ordering visible. The original pressure observer never executed a store operation. The two experiments answer different questions.

## Which rule belongs in the spec?

[RFC 9112 §9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2) orders pipelined responses on one connection. [§9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) discusses failure and timeouts. Neither provides a barrier between two sockets. [§9.3.1](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.1) points retries to [RFC 9110 §9.2.2](https://www.rfc-editor.org/rfc/rfc9110#section-9.2.2). Idempotence concerns the intended effect of repeating a request. A [safe GET](https://www.rfc-editor.org/rfc/rfc9110#section-9.2.1) can still return a different representation.

**Our policy** is to retire the failed connection, preserve the count of delivered responses and leave retries to the caller. The number of callbacks gives no upper bound on the number of requests the origin might execute. An application that needs ordering across connections must establish it separately.

## What did verification add?

* [Lean](../lean/DelayedDelivery.lean) proves that splitting an accepted prefix at the observation point preserves its bytes if the remainder arrives. For a known request boundary and a store sampled immediately on completion, arbitrary partitions within either version give the same result. Moving the final bytes across a version change admits both results. The proof assumes the boundary and store semantics.
* [TLA+](../tla#delayed-delivery) separates delivery from dispatch and also allows loss. TLC finds an execution where a retired connection supplies a later read without any retry. Forcing either fixed value excludes a valid execution. Dropping the snapshot obligation lets a deliberately stale read pass.
* The [Rattle clock contract](../src/rattle/clock/src/lib.rt) bounds the requested wait given elapsed time. The native TCP run exercises the caller. The kernel, dispatch order and store remain outside that contract. The other two clients also rely on their runtime and transport.

[Repeat the 100 observations](../tests/library#blocked-pipeline-writes) or [run the seven-server comparison](../comparison/boundary#replay-a-delayed-get). Raw timing samples and replay hashes are emitted as JSON lines.
