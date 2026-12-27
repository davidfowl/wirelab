# How does a client share its connections?

A client connection carries one exchange at a time. A pool lets many callers send to one origin at once and keeps the number of connections bounded. [RFC 9112 §9.4](https://www.rfc-editor.org/rfc/rfc9112#section-9.4) says that a client ought to limit them.

The pools are [ClientPool.cs](../src/csharp/ClientPool.cs), [client_pool.blood](../src/blood/client_pool.blood) and two in Rattle: [client_pool.rs](../src/rattle/src/client_pool.rs) blocks its caller, and [async_pool.rs](../src/rattle/src/async_pool.rs) [does not](#how-does-a-request-wait-without-a-thread). [client_pool.py](../tests/library/client_pool.py) runs the same cases on all four, except where this page says otherwise.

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

## Where do they differ?

| | C# | Blood | Rattle, blocking | Rattle, async |
|---|---|---|---|---|
| An expired connection with no traffic | A timer closes it | Stays open until the next request or close | Stays open until the next request or return | Its thread closes it |
| A connection the peer ends while idle | Closed at the next request | Closed at the next request | Closed at the next request | Closed at once |
| Opening | An async function returns a stream | The caller names addresses and the pool dials | A function returns a transport | The pool dials one address |
| A waiting request holds | No thread | A runtime thread | A thread | No thread |
| Transports it can reuse | `NetworkStream` only. Another stream is closed after one reply, because nobody can look for idle bytes in it | Sockets | All. If a transport keeps the default `unread`, nobody looks before reuse, and promise 4 holds only for the idle limit | TCP only |
| Limit for opening | 10 seconds unless the caller says otherwise | The caller sets it | The caller sets it | The caller sets it |
| Closing | `DisposeAsync` waits for running requests | `close` waits | `close` returns, `wait_closed` waits | The same. `wait_closed` blocks |
| A request the client refuses | Takes a connection first | Takes a connection first | Takes a connection first | Fails at once |

Each allows 8 connections, 5 seconds idle and 10 seconds of waiting unless the caller says otherwise. The wait does not include opening. A request that already has its place when the pool closes may still open its connection and finish. Closing waits for that too, so an open function that never returns blocks it.

## How does a request wait without a thread?

`AsyncClientPool` in Rattle starts one thread. It owns every socket and deadline and sleeps in one epoll set. `send` encodes the request, leaves it with that thread and returns a future. A request that waits, for a connection or for its reply, is an entry in a table.

- **The request has started when `send` returns**, whether or not anybody polls the future. Dropping the future early gives up its turn. If it already had a connection, that one closes.
- **The parser is the same.** The new code only finds the end of a head, a chunk size or a trailer section, with the same proved line rule, and then calls the blocking client's parser. A [unit test](../src/rattle/src/async_pool.rs) compares the two on 22 replies, each cut in five ways.
- **One absolute deadline covers opening**, one the head going out, and one the reply. A slow peer cannot renew them. Bytes that arrive after the deadline are not used.
- **It refuses `expect_continue`**, which the blocking client offers.
- **Your waker runs on that thread.** It must only schedule the task, as wakers normally do. One that blocks stops every request in the pool.

With a single caller the blocking pool is cheaper, because no other thread has to wake up. [The benchmark](../bench/clients/pool) has the numbers. So we kept both and did not build one on the other.

No test holds a close open here, as the tests do for the others. One thread closes the socket and then frees its place, in that order.

## What does it leave out?

More than one origin, DNS, redirects, retries, TLS, pipelines and streamed bodies. Use a connection of your own for a stream or a pipeline.

The number of waiting requests has no limit of its own. Each waits for at most the wait limit, and the caller bounds how many it starts. A waiting request costs least in the pools that hold no thread for it. The number matters most in Blood, where waiting requests hold runtime threads and a large body needs one more. With 300 callers and two connections, some 4 MB uploads ran into their exchange timeout. With 240 all succeeded.
