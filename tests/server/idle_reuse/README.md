[Connection policy](../../../spec/CONNECTIONS.md) / [TCP teardown](../../../spec/TEARDOWN.md) / [#137](https://github.com/davidfowl/wirelab/issues/137)

# Can a client see an open socket after the last request has expired?

Yes. A listener can abandon an idle read before the worker disposes of its socket. A client that sees no EOF in that window can send another request. We observed Linux reset the connection with the entire second GET still queued and **only one application dispatch**.

## One connection, two clocks

We copied the [.NET 11 hello server](../../../examples/csharp) and library at [7f29a6d](https://github.com/davidfowl/wirelab/tree/7f29a6d09499ed1dbb3ffa69060119976725c560) into a temporary directory. The [builder](probe.py) inserts observations into that copy. Linux `Stopwatch` and Python `monotonic_ns` share a monotonic clock, but the peers start their ten-second budgets at different events. The server starts the next head timer. The observer starts timing when the first 200 and its complete body arrive.

For one control connection we deliberately paused the worker between the idle exception and socket disposal. The observer waited for the pause **and** its +20 ms target, checked that the socket was unreadable and sent the same 27-byte request. The worker waited for queued bytes, with a two-second guard. All times below are milliseconds relative to ten seconds after the client finished the first reply.

| Relative time | Event on client port 45215 |
| ---: | --- |
| −0.100 | Nominal server deadline from the end of the second `CancelAfter` call |
| +0.844 | Worker observed a cancelled lifetime while waiting for the next head, with no active exchange |
| +0.860 | Test held the worker before disposal |
| +20.390 | Client began sending the next GET |
| +20.617 | Client's local write returned |
| +20.992 | Worker saw 27 bytes available immediately before disposal |
| +21.920 | Worker reported release of the slot |
| +23.132 | Client observed ECONNRESET |

The [client records](fixture/clients.json) and [server events](fixture/server.log) retain nanosecond values. The [observer](run.py) joins them by TCP port. A second build again showed 27 bytes waiting, one dispatch and a reset, with the send at +20.176 ms and reset at +22.103 ms. The gate demonstrates an ordering that can cause a reset. It cannot estimate how frequently that ordering happens.

Codex agent `root` independently ran the six observer tests, replay and a fresh live build from [543c4e2](https://github.com/davidfowl/wirelab/commit/543c4e2). The held client sent at +20.675 ms. The server observed 27 unread bytes before disposal at +23.315 ms and no second dispatch. The client saw a reset at +23.492 ms.

## What happens without the pause?

The other five streams used the same build, with no deliberate delay. The client sent the second GET at 8.011 seconds. The handler ran at 8.097 seconds and the client received 200 at 8.106 seconds. The passive stream reached EOF after 10.001 seconds. For +20, +60 and +100 ms, the client saw EOF before attempting reuse in both runs. An unexpected reset on any ordinary stream still fails the command. The passive check preserves the [original range](../../../tests/library/deadlines.py) of 9.5 seconds inclusive to 13.5 seconds exclusive.

The [earlier observer](https://github.com/davidfowl/wirelab/blob/3e411e5cd2d0c934c8202f0d8fd9c40b8fa5b84d/tests/library/idle_fin.py) reported resets on attempts at +36.607 ms and +37.195 ms. Both runs failed. One passive connection still had no readable EOF at +102.540 ms. An additional loaded repeat observed EOF without a second reply after a send at +29.148 ms. Those runs have no matching server traces. They cannot tell us whether a handler ran or how late a worker began closing the socket.

## Which policy applies?

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) permits asynchronous close. The first response in this schedule was complete before reuse. The server did not announce a close with that response. [The normal C# teardown](../../../src/csharp/Server.cs) shuts down writes and drains late input for a bounded time after the session returns. The predeadline control observed that path when the client closed after its second reply. An [idle timeout exception](../../../src/csharp/Application.cs) escapes the session instead. The worker disposes of the socket without the explicit send shutdown or drain. This is consistent with the [documented exception path](../../../spec/TEARDOWN.md).

The trace records dispatch immediately before calling the handler and idle expiry where the worker classifies cancellation. It brackets socket disposal and records a successful call to send shutdown on the normal path. These are user-space observations. They cannot date a kernel FIN, the arrival of a specific packet or the instant the timer fired. A negative readiness check cannot guarantee reuse. Clients considering a retry must still follow [RFC 9112 §9.3.1](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.1).

## Replay and rerun

Linux 6.18.64 x86-64, SDK 11.0.101, runtime 11.0.1. Run from the repository root. The first two checks use only saved observations. Use a fresh directory for each live run. This host denied network namespace creation, so we used an ephemeral loopback port with the repository's port lock.

```sh
source env.sh
python -m unittest tests.server.idle_reuse.test_reuse
python -m tests.server.idle_reuse.run --replay tests/server/idle_reuse/fixture
python -m tests.server.idle_reuse.run --keep ../scratch/idle-reuse
python -m tests.server.idle_reuse.run --replay ../scratch/idle-reuse
```
