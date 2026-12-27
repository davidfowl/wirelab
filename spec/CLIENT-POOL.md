# How does a client share its connections?

A client connection carries one exchange at a time. A pool lets many callers send to one origin at once and keeps the number of connections bounded. [RFC 9112 §9.4](https://www.rfc-editor.org/rfc/rfc9112#section-9.4) says that a client ought to limit them.

The pools are [ClientPool.cs](../src/csharp/ClientPool.cs), [client_pool.blood](../src/blood/client_pool.blood) and [client_pool.rs](../src/rattle/src/client_pool.rs). [client_pool.py](../tests/library/client_pool.py) runs the same cases on all three.

## What does the pool promise?

1. **One origin.** The caller gives the authority and a function that opens a transport. The pool never picks an address.
2. **A maximum.** It counts connections that are opening, in use, idle or closing. A place is free only after its connection has closed, in all three. The [test](../tests/library/client_pool.py) holds a close open at the maximum and sees that nothing opens until it ends. At the maximum a request waits its turn, for a bounded time. If none comes free, it fails and nothing was sent.
3. **Reuse only by permission.** A connection goes back only if its client may send again ([the rule](CLIENT-EOF.md)). A stale one is replaced by a new one, never by another idle one, so a request tries two at most. The one used last is taken first, so that spare ones age and go.
4. **No stale connection.** One idle for longer than the limit is closed instead of used. One that the peer closed, or wrote to, while it was idle is closed too, and the request goes out on another.
5. **At most one send.** After the first byte of a request is offered to a transport, the pool never sends it again. The caller gets the error and decides.
6. **An end.** Closing the pool closes idle connections and refuses new and waiting requests. Running ones finish. After that no connection is left.

## Why not send it again?

A reused connection can fail in two ways that look alike to a caller. The peer may have closed it while it was idle, or it may have died with our request on it. In the first case the origin saw nothing. In the second it may have acted on the request.

The pool moves a request only in the first case, and only when the client itself refused the connection before it offered a byte. It never decides from the kind of an I/O error, because a later failure can have the same kind.

A gap remains. The peer can close just after the client looked and before the request arrives. The caller then gets an error for a request that the origin never read. [RFC 9110 §9.2.2](https://www.rfc-editor.org/rfc/rfc9110#section-9.2.2) lets a client repeat an idempotent request by itself. We leave it to the caller, who knows whether it is safe. Choose an idle limit shorter than the origin's and it seldom happens.

In the same gap the peer can write instead of closing, for example a 408. The client then takes those bytes as the reply. [It cannot tell them apart](CONNECTIONS.md#what-if-the-peer-sends-a-reply-nobody-asked-for).

## Where do the three differ?

| | C# | Blood | Rattle |
|---|---|---|---|
| An expired connection with no traffic | A timer closes it | Stays open until the next request or close | Stays open until the next request or return |
| Opening | An async function returns a stream | The caller names addresses and the pool dials | A function returns a transport |
| A waiting request holds | No thread | A runtime thread | A thread |
| Transports it can reuse | `NetworkStream` only. Another stream is closed after one reply, because nobody can look for idle bytes in it | Sockets | All. If a transport keeps the default `unread`, nobody looks before reuse, and promise 4 holds only for the idle limit |
| Limit for opening | 10 seconds unless the caller says otherwise | The caller sets it | The caller sets it |
| Closing | `DisposeAsync` waits for running requests | `close` waits | `close` returns, `wait_closed` waits |

Each allows 8 connections, 5 seconds idle and 10 seconds of waiting unless the caller says otherwise. The wait does not include opening. A request that already has its place when the pool closes may still open its connection and finish. Closing waits for that too, so an open function that never returns blocks it.

## What does it leave out?

More than one origin, DNS, redirects, retries, TLS, pipelines and streamed bodies. Use a connection of your own for a stream or a pipeline.

The number of waiting requests has no limit of its own. Each waits for at most the wait limit, and the caller bounds how many it starts. This matters most in Blood, where waiting requests hold runtime threads and a large body needs one more. With 300 callers and two connections, some 4 MB uploads ran into their exchange timeout. With 240 all succeeded.
