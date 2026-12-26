# Why can a fresh GET disappear during a clean drain?

A client finishes writing a GET. The old process accepts the connection.
It can still close that socket before admitting the request. The replacement
can answer its own readiness GET even though the original client receives
no reply. This follows from the distinction between [connection ownership](../../../../spec/ACTIVATION.md)
and [head admission](../../../../spec/SHUTDOWN.md#where-the-rfc-ends).

Run from the repository root with Java and the pinned TLC jar.

```sh
python -B bench/rollout/first_request/model/check.py
```

[FirstGet.tla](FirstGet.tla) models one supervisor, an old server A,
a replacement B, one ordinary client on a new connection and one
independent readiness GET. The supervisor keeps the listener across
one swap. The ordinary GET can queue before, during or after shutdown.

| Check | TLC result |
| --- | --- |
| Every run finishes, admitted requests receive a reply, and sockets still queued during drain receive B's reply | Passed with deadlock checking. 910 states generated, 650 distinct. |
| The first GET connected and sent between the stop signal and gate closure must get a reply | Failed after 11 steps. |
| The first GET sent on an accepted socket before the supervisor requests stop must get a reply | Failed after 11 steps. |
| A can discard the response of a dispatched handler during drain | Enabling this control violates admitted request progress. |

## Two shortest counterexamples

Both checks require the ordinary client to see its outcome before the
next readiness GET is queued, and the marker to succeed. Breadth-first
search finds these schedules.

| Check | First four steps |
| --- | --- |
| `Continuity` | Supervisor requests stop → client connects → client finishes sending → A accepts |
| `BeforeStop` | Client connects → A accepts → client finishes sending → supervisor requests stop |

Both traces finish the same way. A closes admission, retires the socket
without dispatch and exits. The ordinary client observes closure without
a reply. The supervisor queues the marker, B starts and B answers the marker.

Move admission ahead of gate closure and A must instead dispatch and
answer. Leave the socket in the queue until gate closure and B takes it.
The original send alone cannot distinguish the three histories.

For [all seven misses](../history.py), a client connected and reconnected
between the stop signal and the supervisor collecting A's exit report.
Physical process exit and collection of the report are separate events.
The model omits the latter and requires the read before the next marker.
The first trace is consistent with those time bounds. The records cannot
establish which server events occurred. The [live rehearsal](../live.py)
exercises the second ordering through the stop signal. It measures
the original socket independently of replacement startup.

## Bounds and assumptions

Weak fairness of `Work` rules out permanent stuttering with an enabled
action. All advancing steps are one-way. Only a completed run can idle
without triggering deadlock detection. Connection establishment places
a socket in the queue in one step. The client send is atomic. Admission
includes reading and validating a complete head. The marker abstracts
a successful, independent exchange with B. The model omits queue order,
deadlines, resource exhaustion, transport faults, retries and multiple
swaps. Handlers and writes finish within grace. A completed write reaches
the client. The model gives no implementation proof or bound on latency.
