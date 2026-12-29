# How does a client share its connections?

A client connection carries one exchange at a time. A pool lets many callers send to one origin at once and keeps the number of connections bounded. [RFC 9112 §9.4](https://www.rfc-editor.org/rfc/rfc9112#section-9.4) says that a client ought to limit them.

The pools are [ClientPool.cs](../src/csharp/ClientPool.cs) in C# and two each in Blood and Rattle. [client_pool.blood](../src/blood/client_pool.blood) and [client_pool.rs](../src/rattle/src/client_pool.rs) block their caller. [async_pool.blood](../src/blood/async_pool.blood) and [async_pool.rs](../src/rattle/src/async_pool.rs) [do not](#how-does-a-request-wait-without-a-thread). [client_pool.py](../tests/library/client_pool.py) runs the same cases on all five, except where this page says otherwise.

## What does the pool promise?

1. **One origin.** The caller gives the authority and a function that opens a transport. The pool never picks an address by itself. It can also [connect by host name](CLIENT-CONNECT.md).
2. **A maximum.** It counts connections that are opening, in use, idle or closing. A place is free only after its connection has closed, in all three. The [test](../tests/library/client_pool.py) holds a close open at the maximum and sees that nothing opens until it ends. At the maximum a request waits its turn, for a bounded time. If none comes free, it fails and nothing was sent.
3. **Reuse only by permission.** A connection goes back only if its client may send again ([the rule](CLIENT-EOF.md)). A stale one is replaced by a new one, never by another idle one, so a request tries two at most. The one used last is taken first, so that spare ones age and go.
4. **No stale connection.** One idle for longer than the limit is closed instead of used. One that the peer closed, or wrote to, while it was idle is closed too, and the request goes out on another.
5. **At most one send.** After the first byte of a request is offered to a transport, the pool does not send it again, unless [you allow it](#can-the-pool-send-it-again) for requests that may be done twice. The caller gets the error, which says [whether it may have been sent](#is-it-safe-to-send-again), and decides.
6. **An end.** Closing the pool closes idle connections and refuses new and waiting requests. Running ones finish. After that no connection is left.

## Can the pool send it again?

Yes, once, if you ask for it: `SendIdempotentAgain` in C#, `send_idempotent_again` in Blood and Rattle. It is off by default.

A reused connection can fail in two ways that look alike. The peer may have closed it while it was idle, just as our request left, or it may have died with our request on it. In the first case the origin saw nothing. In the second it may have acted on the request. [RFC 9110 §9.2.2](https://www.rfc-editor.org/rfc/rfc9110#section-9.2.2) lets a client repeat an idempotent request by itself, because twice has the effect of once. The pool does so only if all of this holds:

| Condition | Why |
|---|---|
| The method is GET, HEAD, OPTIONS, TRACE, PUT or DELETE | The others may do something twice. An origin that gives a GET an effect breaks the RFC, and only you know whether yours does. |
| The connection had answered before | Otherwise it was not idle, and the origin has another reason to end it. |
| The peer ended it, and not one byte came back | After a byte, even of a 1xx reply, the origin has read the request. |
| There is no stream to upload | It was read already. Content in memory can go again. |
| It is the first failure | A second one goes to the caller. |
| Time is left | Both tries share one exchange timeout. Rattle's two limits, for writing and reading, both run from the first try. |

The second try uses a new connection and keeps the place of the first, so the maximum holds. If no connection opens, the answer is still that the request may have been sent.

Go does this [without being asked](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport.go#L827), for the first four methods and [for any request with an `Idempotency-Key`](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/request.go#L1820-L1834). We leave it off, because the pool also serves [a proxy](PROXY.md), where the request is somebody else's.

Without the option the caller decides. Choose an idle limit shorter than the origin's and the race seldom happens. In the same gap the peer can write instead of closing, for example a 408. The client then takes those bytes as the reply. [It cannot tell them apart](CONNECTIONS.md#what-if-the-peer-sends-a-reply-nobody-asked-for).

Apart from this option, the pool moves a request to another connection only when the client itself refused the first before it offered a byte.

[client_again.vigil](vigil/client_again.vigil) states the rule and six ways to get it wrong. [client_again.py](../tests/library/client_again.py) records eight exchanges of each of the five pools, and the model judges [the marks](vigil/traces/client_again.trace). Each pool also fails [a test](../evidence/check-client-pool.py) with any of seven mistakes in it.

## Is it safe to send again?

Every failure of a pool answers that with one of two things. **Nothing was sent**, so another try cannot repeat the request. Or **it may have been sent**, and only a caller who knows the request can decide. The second is the answer from the moment the first byte is offered to a transport, whatever happened then. If a pool cannot know, it is the second too.

| | C# | Blood | Rattle |
|---|---|---|---|
| The answer | `MayHaveBeenSent` of an `IClientFailure` | `result.may_have_been_sent()` | `error.may_have_been_sent()` |
| Nothing was sent: | | | |
| · the client does not send such a request | `Refused` | `Invalid` | `Refused` |
| · no place in time | `PoolFull` | `Full` | `Full` |
| · the pool was closed | `PoolClosed` | `Closed` | `Closed` |
| · no connection | `Unopened` | `Unopened` | `Unopened` |
| · the caller gave up first | `Canceled` | `Cancelled` | The future is gone |
| It may have been sent: | | `Failed`, with a fault | `Failed`, with a fault |
| · out of time | `TimedOut` | `TimedOut` | `TimedOut` |
| · the caller gave up | `Canceled` | `Cancelled` | The future is gone |
| · the peer ended or reset the connection | `Ended` | `Ended` | `Ended` |
| · the reply breaks the protocol or a limit | `BadReply` | `BadReply` | `BadReply` |
| · the caller's source, destination or callback failed | `Local` | `Local` | `Local` |

In C# every such exception is an `IOException`, except that a cancelled call throws an `OperationCanceledException` and a closed pool an `ObjectDisposedException`, as .NET code expects. The first error is the inner exception. A program sends again like this:

```csharp
catch (Exception error) when (error is IClientFailure { MayHaveBeenSent: false, Reason: not ClientFailureReason.Refused })
```

- **The reason is a hint and the answer is a rule.** Do not send again because of a reason. A reset can come after the work was done.
- **Two reasons can be true at once.** A peer that breaks the framing in its last bytes and then ends the connection may count as either in Blood's blocking pool. The async pools look at a head or trailer section only when all of it is here, so a peer that sends half a line of nonsense and waits counts as out of time.
- **A connection you use without a pool** reports its errors as before. Only the pools give these answers.

The tests compare the answer with what the peer received. In [every interruption](#what-if-a-request-is-interrupted) the peer has the request, and no pool may say that nothing was sent. [client_pool.py](../tests/library/client_pool.py) covers each reason. [Altered clients](../evidence/check-client-interrupt.py) that notice too late that they sent something, or blame the wrong side, fail. [client_failure.vigil](vigil/client_failure.vigil) shows why the first offered byte decides: a client that waits for the last one, or that reads it from the kind of error, does the work twice.

[retry.vigil](../vigil/models/retry.vigil) states when a client may send again. No build is judged against it. [What our pools do](#can-the-pool-send-it-again) has a model of its own.

## What if a request is interrupted?

The peer can go silent, end the connection or reset it, and the caller can give up. In every case:

- **The call ends once.** An end, a reset and a cancelled call end it at once. Silence ends it at the exchange deadline, and a byte now and then does not move that deadline. Rattle has one limit for writing the request and one for the reply.
- **A reply that was cut is a failure.** Only a reply whose length is [the end of the connection](FRAMING.md) can end that way, and only after its head.
- **The connection closes, and then its place is free.** Nothing more is sent on it, and the request is not sent again.

[The test](../tests/library/client_interrupt.py) stops four replies after every byte, an upload at five points and `100 Continue` after every byte. It does this on connections that were used before, 48 at a time, and then fills the whole pool again. That makes 760 to 1,015 interruptions for each of the five clients. Rattle's blocking client cannot be cancelled. The async pools refuse `Expect`. [38 altered clients](../evidence/check-client-interrupt.py) fail it. [client_places.vigil](vigil/client_places.vigil) states who holds the place and when.

**Not tested:** a real network that loses packets, other operating systems, TLS in Rattle's pool [without a thread for each request](TLS.md), and streamed bodies at every byte.

## How does it stream?

All five pools can read an upload from a source and write a reply to a destination.

| | C# | Blood | Rattle |
|---|---|---|---|
| Download | `DownloadAsync(request, destination)` | `download(req, write)` | `download(&request, sink)` |
| Upload | `ClientRequest.Upload` with either call | `upload(req, length, read, write)` | `upload(&request, upload, sink)` |
| Async pool | The same calls | `start_streaming` and `run_streaming` | `stream(&request, streams)` |
| "Not now" in the async pool | An awaited read or write | `ClientFlow.Later`, then `resume(tag)` | `WouldBlock`, then `ClientResume::resume` |

- **The place stays taken** until the caller has the last byte. A slow source or destination keeps a connection from others, and its time counts against the exchange deadline.
- **A failure closes the connection**, then frees its place. This holds for a source, a destination and a cancelled call. After a failed source the origin never sees a complete request.
- **The source is read once**, and only after a connection accepted the request. So a stale connection costs none of it.
- **A failed download can leave a prefix.** Publish the destination only after the call succeeds.
- **A slow caller holds up nobody else.** In the async pools of Blood and Rattle one loop calls every source and destination, so they must not block. One that has to wait says so and resumes later. Until then the client reads no more from that connection, so the peer has to wait as well. [client_resume.vigil](vigil/client_resume.vigil) shows that a resume at the same moment is not lost.
- **Memory stays small.** In our runs a 16 MiB stream raised it by at most 0.7 MiB in C# and 0.2 MiB in Blood and Rattle. The test allows 4 MiB.

### How large may it be?

A client takes at most 16 MiB in each direction unless its caller says otherwise. `MaxRequestBodyBytes` and `MaxResponseBodyBytes`, or `max_request_body_bytes` and `max_response_body_bytes`, set another limit, up to 1 PiB. A proxy that serves strangers should keep one it can afford.

- **Content in memory stays at 16 MiB**, whatever the limit. A larger one is for a source or a destination.
- **The time limits do not grow with it.** Raise them too for a long transfer.
- **Too many small chunks end the exchange.** The framing of all chunks may take 1 MiB. That is enough for 16 MiB of content, but not for any amount of it. So with a larger limit each chunk earns back 16 bytes and twice its content, up to the same 1 MiB. One-byte chunks then never run out, and 100 bytes of extension on each still do. [Go counts in the same way](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/internal/chunked.go#L43-L83) and allows 16 KiB. The [servers](FRAMING.md) keep a fixed 1 MiB, since they take 16 MiB at most.

[client_large.py](../tests/library/client_large.py) sends and receives more than 4 GiB through every client. The client's peak memory may grow by 16 MiB over a small exchange. [Altered clients](../evidence/check-client-large.py) keep 32 bits of a size, forget a limit, or earn too much or nothing for a chunk, and the test fails each.

**In C# and Rattle a caller can also take the head first.** `OpenAsync(request)`, or `open(&request, upload)`, returns when the head of the reply is here. Then the caller copies the content once, or gives it up by disposing or dropping the reply. [The proxy](PROXY.md) needs this, since it cannot answer before it knows the status. In C# a caller that does neither still loses the connection at the exchange deadline, so a forgotten reply cannot keep a place. [client_reply.vigil](vigil/client_reply.vigil) states that, for a caller that copies, gives up, forgets or comes back at the last moment. In Rattle a reply that nobody reads keeps its place until it is dropped. Blood has no such call. Its [proxy](PROXY.md) gets the head before the content from inside the client. Rattle's async pool does not have it yet.

[client_streams.vigil](vigil/client_streams.vigil) states who holds the place. [Altered pools](../evidence/check-client-pool.py) free it early, hold a whole reply in memory, hide a failed source or destination, read the source too soon, or lose a resume, and the test fails each.

## Where do they differ?

| | C# | Blood, blocking | Rattle, blocking | Blood and Rattle, async |
|---|---|---|---|---|
| An expired connection with no traffic | A timer closes it | Stays open until the next request or close | Stays open until the next request or return | A timer closes it |
| A connection the peer ends while idle | Closed at the next request | Closed at the next request | Closed at the next request | Closed at once |
| Opening | An async function returns a stream | The caller names addresses and the pool dials | A function returns a transport | The pool dials one address |
| Opening [by host name](CLIENT-CONNECT.md) | `ClientConnect.To` as that function | `ClientPool.connecting` | `ClientConnect::open` in that function | `AsyncClientPool.connecting` |
| A waiting request holds | No thread | A runtime thread | A thread | No thread |
| Transports it can reuse | `NetworkStream` only. Another stream is closed after one reply, because nobody can look for idle bytes in it | Sockets | All. If a transport keeps the default `unread`, nobody looks before reuse, and promise 4 holds only for the idle limit | TCP only |
| Limit for opening | 10 seconds unless the caller says otherwise | The caller sets it | The caller sets it | The caller sets it |
| Closing | `DisposeAsync` waits for running requests | `close` waits | `close` returns, `wait_closed` waits | `close` returns, and [the loop](#how-does-a-request-wait-without-a-thread) ends after the last request |
| A request the client refuses | Takes a connection first | Takes a connection first | Takes a connection first | Fails at once |

Each allows 8 connections, 5 seconds idle and 10 seconds of waiting unless the caller says otherwise. The wait does not include opening. A request that already has its place when the pool closes may still open its connection and finish. Closing waits for that too, so an open function that never returns blocks it.

## How does a request wait without a thread?

`AsyncClientPool` in Rattle and in Blood has one loop. It owns every socket and deadline and sleeps in one poll set. A request that waits, for a connection or for its reply, is an entry in a table.

| | Rattle | Blood |
|---|---|---|
| Who runs the loop | A thread that the pool starts | The task that calls `run` |
| Starting a request | `send` returns a future | `start` takes a tag |
| Getting the result | Await the future | `run` calls you back with the tag |
| Giving up | Drop the future | `cancel` with the tag |
| Closing | `close` returns, `wait_closed` blocks | `close` returns, `run` returns after the last request |
| What must not block | Your waker | Your callback |

Blood has no futures and cannot store a closure, so the callback belongs to `run`. Put the results in a channel if other tasks need them.

- **The request has started when `send` or `start` returns.** Giving up early frees its turn. If it already had a connection, that one closes.
- **The parser is the same.** The new code only finds the end of a head, a chunk size or a trailer section, with the same proved line rule, and then calls the blocking client's parser. A unit test for [Rattle](../src/rattle/src/async_pool.rs) and one for [Blood](../src/blood/async_pool_tests.blood) compare the two on 22 replies, each cut in five ways.
- **Deadlines are absolute.** A slow peer cannot renew them, and bytes that arrive after the deadline are not used. Opening has its own. Then Rattle has one for the head going out and one for the reply, and Blood one for the whole exchange, as in the blocking clients.
- **They refuse `expect_continue`**, which the blocking clients offer.
- **Whatever blocks in your waker or callback stops every request in the pool.**
- **In Blood each started request gets exactly one result**, also if the task that runs the loop is cancelled.

With a single caller Rattle's blocking pool is cheaper, because no other thread has to wake up. [The benchmark](../bench/clients/pool) has the numbers. So we kept both and did not build one on the other.

No test holds a close open here, as the tests do for the others. The loop closes the socket and then frees its place, in that order.

## What does it leave out?

More than one origin, for which there is [another client](CLIENT-HOSTS.md), redirects, retries and pipelines. [TLS](TLS.md) comes from below, in C# through the function that opens a connection and in Blood through a layer. Rattle does not have it yet. Use a connection of your own for a pipeline. The async pools of Blood and Rattle also have no `Expect`, no interim replies and no upload trailers.

The number of waiting requests has no limit of its own. Each waits for at most the wait limit, and the caller bounds how many it starts. A waiting request costs least in the pools that hold no thread for it. The number matters most in the blocking Blood pool, where waiting requests hold runtime threads and a large body needs one more. With 300 callers and two connections, some 4 MB uploads ran into their exchange timeout. With 240 all succeeded.
