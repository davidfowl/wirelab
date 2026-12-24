# Can B finish while A stays connected?

Client A sends a GET and receives a complete response. It leaves the connection open. Client B sends a GET on a fresh connection. **With a free slot, B must be able to finish even if A never sends another byte.**

```mermaid
sequenceDiagram
    participant A as Client A
    participant S as Library listener
    participant B as Client B
    A->>S: GET /
    S-->>A: 200 Hello World!
    Note over A,S: A keeps its socket open
    B->>S: GET / on a new socket
    S-->>B: 200 Hello World!
    A->>S: GET / on the original socket
    S-->>A: 200 Hello World!
```

The last GET matters. Closing A to make room for B would look like progress if the test stopped after B's response.

## What did the old spec allow?

[RFC 9112 §9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2) orders responses on **one** connection. Our [pipeline model](PIPELINING.md) goes further and checks that a GET observes the preceding PUT. Our [deadline tests](TEARDOWN.md) check that a fresh request succeeds **after** an incomplete exchange expires. A server that accepts only one connection at a time can satisfy both obligations.

[RFC 9112 §9.4](https://www.rfc-editor.org/rfc/rfc9112#section-9.4) discusses concurrency and connection limits. It gives no minimum server capacity or scheduling guarantee. The following is a local service requirement for the public listeners. A caller using a single-connection API owns admission and scheduling.

## What does the listener promise?

A slot covers a connection from acceptance through teardown, including idle reads. The TCP listen backlog can hold pending connections outside this count. A successful handshake alone says nothing about HTTP progress.

* **Bound.** Never serve more than the configured number of simultaneous connections.
* **Progress.** For one waiting client with a complete valid request, if a slot is available or becomes available, the listener must eventually accept, dispatch and finish the response without requiring another client's release. Assume a functioning transport, runnable workers that receive CPU time, a terminating handler and a client that reads. No other clients compete for the free slot in this scenario.
* **At capacity.** A new request may wait. In the test, one occupied slot is released and the queued request must finish while the remaining clients stay connected.
* **Application state.** One connection owns its parser and buffers. Distinct connections may enter the handler concurrently. In the comparison store, once a PUT succeeds, a later GET on another connection must see the new bytes in the absence of intervening writes. The application owns synchronization. No store lock spans socket I/O.

## How do we know the rule matters?

[Isolation.tla](../tla/Isolation.tla) starts with one queued request and zero or more idle clients. TLC explores capacities one through three. Weak fairness applies to acceptance, dispatch and writing. There is deliberately no fairness requirement on releasing idle clients. Requiring every idle client to leave eventually would hide the bug again.

| Model | Progress once all idle clients leave | Progress with a free slot | Capacity bound |
| --- | --- | --- | --- |
| Independent workers | Pass | Pass | Pass |
| Wait for every idle client before accepting | Pass | Fail | Pass |
| Accept, then wait for a lock held by an idle reader | Pass | Fail | Pass |
| Accept even at capacity | — | — | Fail |

With two slots and one idle client, the serial model can stay queued forever. The lock variant can stay accepted forever. Both satisfy the earlier recovery guarantee. Run [the checker](../tla/check-isolation.py) with `python tla/check-isolation.py`.

## What did the libraries do?

The original results at `ba7f490` count readable replies within one second before releasing A. The revised [socket test](../tests/library/isolation.py) requires the whole response and EOF in that window, then reuses every idle socket. Each count represents three trials on loopback. One second is a regression threshold below the ten-second header timeout.

| Public listener | Before, 1 idle | Before, 4 idle | Current default slots | After, 1 idle / 4 idle / all but one idle |
| --- | ---: | ---: | ---: | ---: |
| [C#](../src/csharp/Server.cs) | 3/3 | 0/3 | 128 async slots | 3/3 · 3/3 · 3/3 |
| [Blood](../src/blood/listener.blood) | 0/3 | — | 8 scoped tasks | 3/3 · 3/3 · 3/3 |
| [Rattle](../src/rattle/src/lib.rs) | 0/3 | — | 8 blocking threads | 3/3 · 3/3 · 3/3 |

All three recovered when a single slot opened at capacity. A separate [comparison](../comparison/boundary) ran the following schedule on Kestrel, Go, Node, nginx and the three library stores. All seven passed.

1. A creates a key and stays connected. B reads the stored value.
2. A starts a PUT to a different key. It receives 100 Continue and sends only two of three bytes.
3. B replaces the first key and receives 204 **before** A sends the last byte.
4. A finishes the upload and reads B’s replacement. B reads the complete upload. See [how to reproduce the tests](../tests/library#independent-connections).

The model checks an abstract scheduler. It does not prove OS scheduling, enforce deadlines, verify resource ownership in compiled code or bound tail latency. The socket test samples real executions. The [finite queue test](../bench/RECOVERY.md) adds competing waiters and one paused reader. Sustained load, cancellation, shutdown and process budgets remain open. For example, 128 simultaneous 16 MiB request bodies alone could account for 2 GiB before accounting for copies, headers or responses. Size the body and connection limits together.

## Is the last worker available again?

Put four clients in the backlog while all slots are occupied. Release one slot.
Each waiting client sends a complete request and reads the reply to EOF. A
client may leave its sending side open indefinitely. A **finite** batch must
finish and return the worker to the listener. There is no FIFO requirement.
A connection in teardown still owns its slot.

[WaitingRoom.tla](../tla/WaitingRoom.tla) abstracts the other slots away.
TLC explored 406 distinct states for four waiters, with deadlock checking
enabled and a terminal self-loop. Weak fairness covers admitting an eligible
request, completing the reply and releasing a draining worker. The release
action abstracts the expiration of a bounded drain or earlier completion.
The model assumes a functioning timer. Neither opening the first slot nor
returning a FIN from a client has a fairness assumption.

Consider a worker that requires a peer FIN before releasing its slot.

1. One slot opens. The worker takes a request, sends the reply and shuts down its write side.
2. The peer reads EOF and leaves its own write side open.
3. The worker stays in teardown. No other worker becomes available.

The `waitForFin` variant passes `OneReply` and violates `Recovery`.
Requiring fairness on the peer would erase this schedule. The `overbook`
variant breaks the capacity invariant while a worker still owns the slot.
Run `python tla/check-isolation.py` for both models and the weakened checks.

The [native replay](../bench/RECOVERY.md) checks all four clients and then
sends a fifth request to observe that the last worker is available. This
finite schedule cannot establish fairness under a continuous stream of new
arrivals or a deployment latency bound.
