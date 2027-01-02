# How each server is built

WireLab has four HTTP/1.1 servers in [C#](#c-on-net-11), [Blood](#blood), [native Rattle](#native-rattle) and [C17](#plain-c-on-linux). This page shows how each one handles threads, parsing and the life of a connection, and how that compares with the production servers we study.

**Keep this page current.** If a change alters a threading model, a parser limit or a step in the connection's life, update this page in the same change. [CONTRIBUTING.md](../CONTRIBUTING.md#merge-without-a-pull-request) lists it with the other shared files.

## What the servers share

### What the fixture exercises

The C#, Blood and Rattle protocol fixtures use their [library session](../src/#how-much-code-does-a-fixture-test-exercise)
for ordinary echo and health. The [lifetime control](../tests/library/README.md#does-the-fixture-use-the-public-session)
changes the shared close decision in Blood and Rattle. Fixture and Hello
must both stop after the second reply while keeping different health
responses. Their listeners still differ. A slow peer holds a fixture
worker in these two languages. Use the public listeners for concurrency
and memory comparisons.

The [C17 example](../src/c/app/example.c) and [fixture](../src/c/fixtures/test_listener.c)
link the same static library. Both echo a POST. Only the fixture serves
`/health`. [Shared checks](../src/c/tests/listener_checks.py) exercise both paths.

### The life of a connection

```mermaid
stateDiagram-v2
    [*] --> Accepted
    Accepted --> Idle: slot taken
    Idle --> Head: reader gets first byte
    Idle --> Closing: listener full, client waiting, idle threshold reached
    Idle --> Closing: client closes or 10 s pass
    Head --> Rejected: bad syntax, too large, or 10 s pass
    Head --> Admission: head valid
    Admission --> Rejected: body limit or capacity exceeded
    Admission --> Body: admitted before Continue
    Body --> Rejected: bad framing, or 30 s plus 1 s per 64 KiB received pass
    Body --> Handler: body complete, or handler reads it
    Handler --> Writing
    Writing --> Idle: keep-alive, fewer than 1,000 requests
    Writing --> Closing: close requested, error, or request 1,000
    Writing --> Closing: listener full and client waiting
    Handler --> Switched: Upgrade or CONNECT accepted
    Rejected --> Closing: error reply sent
    Closing --> [*]: send FIN, discard late input up to 100 ms
    Switched --> [*]: new owner finishes
```

The C17 listener considers idle retirement after 250 ms under pressure. Each phase has one deadline that progress cannot renew. A slow client cannot extend the head deadline by sending one byte at a time. Only a connection in `Idle` can be closed for another client without a warning. Once the reader gets the first byte, idle retirement cannot interrupt that request. A client can still send before it learns of a close.

### Endpoint plans and shared admission

**Attach workload policy to the endpoint. Use the current request to decide how much work to do.** A health check, an event receiver and a streaming upload can share one listener. Each can pay for a different set of features. The server still controls the resources they share.

This is a **cross-layer optimization**. We flatten the work on the request path by passing application knowledge down to the layers that can use it first. The parser can validate an unneeded field and discard it before allocating storage for the handler. The body reader and admission controller can use the same endpoint limit before buffering starts. Dispatch can call the already selected handler without routing again.

Only checked declarations flow down. The parser never calls application code to decide how to interpret a message. The endpoint cannot waive a protocol check or grant itself capacity. The layers keep their responsibilities even when they share a decision.

| Where a decision belongs | What is known there | Example |
|---|---|---|
| Endpoint registration | What the workload needs on every call | Bind the handler, selected fields, body mode, byte ceiling and optional concurrency cap once. |
| Request processing | What this particular message needs within that policy | Retain only selected fields that occur. Use the validated framing and length to compute the charge. |
| Server admission | What all active requests can afford together | Enforce connection and worker limits, the shared byte pool and the plan's active request cap. Refuse work that cannot fit. |

For example, two requests to the **same** `POST /echo` endpoint can each deliver a single byte. With `Content-Length: 1` the server can reserve one byte. With chunked framing it must allow for the whole 4 KiB endpoint limit until output finishes. Neither request can raise that limit. The handler makes no second routing or framing decision.

| Example workload | Initial fields kept for the handler | Decoded body limit | Buffered bytes reserved | In-flight limit |
|---|---|---:|---|---|
| `GET /` | None | 0 | 0 | Shared |
| `POST /echo` | Every `X-Trace` value in order | 4 KiB | Declared length, or 4 KiB for chunked | Shared |
| `POST /upload` | None | 6 KiB | 0, read as a stream | One upload, also counted against the shared limit |

These are the [example plans](../bench/representations/endpoints/), with an 8 KiB listener body limit, an 8 KiB shared buffer budget and room for four active requests. Two chunked echoes can reserve the entire pool. A third buffered byte gets 503. One upload and a health check can still run if connection slots are available. A second upload gets 503 even when there is shared capacity. A concurrency cap alone does not reserve a worker for health checks.

1. **Match once per request.** After parsing the request line, look up the exact method and path. Both are case sensitive. The path excludes the query and keeps escapes intact. The matching entry supplies the field selection, body mode, byte ceiling, concurrency limit and handler. A pipelined successor starts with a fresh lookup.
2. **Validate every field.** The selection controls what the application keeps. The protocol still checks all fields and applies its own rules for authority, framing, credentials and limits. Declare every field needed for application policy. Authorization remains the application's responsibility. Trailers stay separate.
3. **Admit before sending 100 Continue.** The smaller of the listener and endpoint body limits applies. Check a known length before dispatch. Acquire any required endpoint and shared permits and [buffer credit](../spec/CONNECTIONS.md#how-much-body-data-may-a-listener-admit) without queueing. A valid unmatched upload receives 404 and closes without Continue. An oversized request gets 413. Exhausted capacity gets 503.
4. **Dispatch and release.** Buffered handlers receive the completed message. Streaming handlers read through the server's bounded decoder. The same decoded limit applies when draining. A streaming handler must reach the verified end before relying on a complete message. Keep grants through output and return them on completion or abort. In C#, a callback still running after cancellation retains its grant until it finishes.

[C#](../src/csharp/Endpoints.cs) binds an ordinal method/path dictionary to the plan. [Blood](../src/blood/endpoints.blood) scans a small table and borrows at most one declared field name per endpoint. [Rattle](../src/rattle/src/endpoints.rs) binary searches a sorted table. All three keep the full handler and [path-only projection](../bench/representations/paths/) APIs for applications that own dispatch. The endpoint layer lives in the libraries. The workload declarations and measurement code live in their consumers.

#### What a synchronous endpoint can avoid

A callback that needs one initial field can declare **required** (exactly one line), **optional** (zero or one) or **repeated** (all lines in order). A missing required line or a second single-valued line gets 400 before the server reserves a body or sends 100 Continue. An empty line counts as present. A comma inside a value belongs to that field's grammar. The application still has to validate the value. A trailer cannot satisfy an initial-field requirement.

| What the application knows | Where the server can use it |
|---|---|
| The handler reads one name | Bind the name at registration. Count matching lines after head validation. The callback reads the selected values directly. |
| The callback finishes synchronously | Borrow decoded input for the call. C# can keep a pooled block through the write. Blood moves the body after the borrow ends. Rattle lets the callback consume the view and take the buffer. |
| The response is fixed text | Prepare the representation once. The ordinary writer still controls status rules, Date, framing, HEAD suppression, deadlines and connection reuse. |
| Only some calls need a query | Expose the raw text after the first question mark on demand. Preserve the distinction between an absent and an empty query. |

The [runnable consumers and measurements](../bench/representations/specialize/) show where each language still allocates. A borrowed view can avoid an ownership copy even when parsing or reassembling the message needs storage. Use the general API for a retained request or more than one selected field name.

The [storage measurements](../bench/representations/gains/) illustrate three decisions that need no extra handler options. C# shares the literal `/` only for that exact raw target. Blood uses one request-owned value slot when the matched endpoint permits at most one line. It counts a duplicate without growing a list. Rattle visits a complete field in the input buffer before advancing the reader. A split line still needs scratch storage. All three validate the same bytes and retain only data whose lifetime permits it. The measured allocation savings depend on the workload. They do not guarantee lower process memory or latency.

This follows the same storage principles as [Kestrel's known fields](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpHeaders.Generated.cs#L382-L433) and [nginx's request-scoped fields](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L1505-L1532). [Go's general header reader](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/textproto/reader.go#L531-L601) shares backing storage for initial values. WireLab can discard unselected application values early because the endpoint names them in advance. Its specialized API is narrower than a general header collection. These are source comparisons from [the design study](https://github.com/davidfowl/wirelab/issues/242). No comparative throughput result follows.

#### Adding another policy

First ask what the application knows at registration, what only the validated message can tell the server, and what must be shared across workloads. Bind the invariant part to the matched entry. Reuse the parser's decisions and give any acquired resource one clear owner through release. Keep validation, framing, connection reuse, deadlines and the final wire response under protocol control.

For example, a future endpoint could declare which query keys it needs. A request with no query could skip building a collection. A request with a query could decode the requested keys once under shared parsing limits. This would require explicit duplicate and decoding rules. The current API leaves splitting and decoding to the application.

### Parsing

| Rule | Value | Why |
|---|---|---|
| Line endings | CRLF only | Servers that disagree about a bare LF can be made to disagree about where a request ends |
| Request line or field line | 8 KiB | Bounded before any allocation |
| Whole head, and whole trailer section | 64 KiB, 100 fields | Same |
| Body | 16 MiB per request, and a shared budget across connections | Limits aggregate buffered request bodies |
| Chunk framing | Counted separately from the payload | A small body cannot carry megabytes of framing |
| `Transfer-Encoding` with `Content-Length`, repeated or unknown codings | Rejected, connection closed | These are the request smuggling inputs |
| A bad line in a head or trailer section | [Refused when it arrives](../spec/TEARDOWN.md#when-is-a-bad-request-refused) | A refused request should not hold a slot while the rest of it trickles in |
| `%00` in a target | [Rejected](../spec/TARGETS.md#can-a-target-hold-an-encoded-nul) | A zero byte can end a string early in whatever reads the path next |

The decisions that matter most are finite tables. Which framing applies, whether a connection may be reused, whether a switch is allowed. We write each table once in [Lean](../lean), prove properties of it, and [generate](../tools/generate.py) the tables for C#, Blood, Rattle and [C17](../src/c/core/policy.h). The gate checks regeneration and compares C reader results with Lean.

The [C reader checks](../src/c/README.md#what-the-proof-establishes) also cover buffer bounds under stated assumptions. The table proofs alone do not cover parsing loops, clocks or the operating system. [READINESS.md](READINESS.md) lists these gaps.

## C# on .NET 11

```mermaid
flowchart LR
    L[Listening socket] --> S1[Slot task 1]
    L --> S2[Slot task 2]
    L --> SN[Slot task N]
    W[Watcher task] -. cancels pending idle read .-> S2
    S1 --> H[Handler, async]
    E[Socket watch, one thread] -- serves what it finds --> S1
    E --> S2
    E -- expensive or many --> P[.NET thread pool]
    P --> SN
    U[Second thread] -. takes the watch from a blocked handler .-> E
```

- **Threads.** No thread per connection. `MaxConnections` slot tasks (128 by default, up to 16,384) each accept one connection, serve it, and accept again. They wait without holding a thread. [Server.cs](../src/csharp/Server.cs)
- **Socket watch.** On Linux [one thread](../src/csharp/SocketWatch.cs) waits for every connection in the process and serves what it finds, as an nginx worker does. .NET itself would read the event on one thread and continue the request on another, which cost more than the request. A handler may block: a second thread then [takes the watch](../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection) after a millisecond or two, and the thread pool serves everything for a while. The pool also gets a share when requests are expensive or many arrive at once. On other systems connections use .NET's sockets as before. `ServeConnectionAsync` is unchanged, because its host owns the stream. Each watcher names itself on entry so Linux can [count workers during a blocking callback](../bench/csharp/watch_count/).
- **After FIN.** The [C# listener](../spec/CONNECTIONS.md#what-can-a-half-closed-c-connection-keep) waits for readiness before renting an 8 KiB discard window. [nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L3756-L3846) likewise waits for an event and uses a local buffer in its lingering close handler. C# needs a lease across an asynchronous read. Both release the buffer between waits. This is a source comparison. The [measurements](../tests/server/drain_window/) compare C# builds only.
- **Startup.** One shared task releases all slots after registration and creation of the aggregate wait. The [failure path](../spec/SHUTDOWN.md#who-owns-a-queued-get-if-c-startup-fails) releases them without accepting and joins them before returning the error. The wait happens once per slot. [Go starts a goroutine after accept](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3803), so it has no equivalent fixed pool to prepare. Our [startup comparison](../tests/server/shutdown/slot_start/) measures the cost to the first waiting client separately from the time to reach every handler.
- **Parsing.** [Wire](../src/csharp/Wire.cs) rents an 8 KiB input buffer per connection and clears it on return. Selected field names and values have independent storage.
- **Body ownership.** A synchronous [borrowed endpoint](../src/csharp/BorrowedEndpoint.cs) can read a positive fixed body directly when the entire body is already in the input window. [Session](../src/csharp/Server.cs) still checks admission, reserves the bytes and advances the payload once. It leaves any pipelined successor unread. The handler receives a span. An echo can keep the slice through the last response write, including a write still pending after cancellation. Only then can the connection reuse the window and refund the budget. Split and chunked input still take the ordinary payload path, and handlers that may retain a request never borrow this slice. The [held-write and socket checks](../bench/representations/ownership/integration/) exercise both paths. As in [Kestrel’s header reader](../bench/representations/borrowing/README.md), a complete input window avoids staging. That comparison concerns the parsing technique. It does not establish equivalent body lifetimes or a throughput advantage.
- **Connection life.** Every wait takes a cancellation token, so a deadline or a stop ends it. When the listener is full and a client is waiting, the next connection to finish a request [says so in its reply and leaves](../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first). For peers that stay silent, one [watcher task](../src/csharp/IdleSlots.cs) looks every 100 ms while the listener is full. Like [nginx](../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot) it selects a bounded batch of the longest idle connections. C# checks for [queued input](../spec/CONNECTIONS.md#what-if-a-byte-is-waiting-in-the-socket) before cancelling the selected first read. It [keeps the first selection visible](../spec/CONNECTIONS.md#why-did-one-waiter-displace-30-peers) through cancellation and teardown. Each watcher poll probes at most 32 sockets. A worker whose idle read was cancelled [checks its own queue once more](../spec/CONNECTIONS.md#what-if-input-arrives-during-idle-cancellation) before ending input. If all probes fail and more candidates remain, the [next poll continues past those peers](../spec/CONNECTIONS.md#can-32-readable-peers-hide-a-silent-one). The watcher still scans every slot for pending retirements. If the read has returned a byte, the worker finishes the request under the existing deadline. A [split GET](../spec/CONNECTIONS.md#who-can-end-a-pending-read) tests that window. We have no equivalent race measurement for nginx, Go or Kestrel.
- **Handlers** are asynchronous and can stream requests and responses, send Early Hints, and take over the connection after an Upgrade.
- **Time and scheduling.** Every deadline reads `ServerOptions.TimeProvider`. Our [seeded schedules](../spec/SIMULATION.md) control transport completions, timers and posted work on a single thread. The ordinary library runs buffered, streaming, duplex, interim response and protocol switch cases. A separate build maps sockets to a scripted listener for admission, retirement and shutdown. Go also [uses a simulated listener and clock](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L8372-L8436). .NET timers count whole milliseconds. `Date` fields still use the system clock.

### Changing versions on a borrowed listener

The [C# host](../src/csharp/Http11/README.md#give-existing-clients-time-before-shutdown)
can cancel accepts and keep request admission open on established
connections for a bounded interval. This is an extra timer per listener
using the opt-in overload. It adds no timers or linked tokens per request.
All normal phase deadlines still apply. See the
[contract](../spec/ACTIVATION.md#preparing-a-borrowed-c-listener).

[Blood](../spec/ACTIVATION.md#preparing-an-inherited-blood-listener)
can acknowledge removal of its descriptor under the accept mutex.
The listener has two extra flags and a separate accept wake slot per
worker. The controller uses a timed wait. This adds no per-request timer.
A previously accepted peer still belongs to the old process. In
[eight matched pairs](../tests/server/shutdown/handover/blood/) the
replacement answered first and the old process completed all eight
partial GETs with preparation. Direct stop completed none of those GETs.

[Native Rattle](../spec/ACTIVATION.md#preparing-an-inherited-rattle-listener)
also separates the two decisions on request. Like Kestrel, it can give up
the listener before draining requests. Its acknowledgement orders the
last accept under a mutex, while a worker can still be publishing the
socket. An opt-in listener counts accept batches through publication and
uses the existing keeper for expiry. No extra thread or per-peer timer is
needed. [The two-process test](../tests/server/shutdown/handover/rattle/)
checks that a peer waiting for a slot stays with its original generation.
It does not compare restart speed with the upstream servers.

We read the pinned sources and the Go test below. These are design
comparisons. We did not run the upstream servers in this experiment.

* [Kestrel unbinds before closing connections](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Infrastructure/TransportManager.cs#L124-L153).
  It also [awaits the accept loop](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Infrastructure/TransportManager.cs#L184-L188).
  The C# cancellation signal lacks that completion guarantee. Blood
  acknowledges descriptor removal without joining active peers. This is why
  the [model](../tests/server/shutdown/handover/model/) accounts for
  an accept that settles after cancellation.
* [nginx closes listening sockets and then idle connections](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/os/unix/ngx_process_cycle.c#L761-L770).
  We deliberately give existing peers a separate interval when requested.
* [Go treats new connections as idle after about five seconds](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3533-L3555).
  [TestServerShutdownStateNew](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L6099-L6143)
  motivated our [silent peer test](../tests/server/shutdown/handover/Program.cs).
  Our timer runs from the preparation signal and covers all existing
  peers, independently of their age. It can add delay to replacement.

## Blood

```mermaid
flowchart LR
    L[Listening socket] --> P[One poll set]
    Q[Quiet connections] --> P
    P --> W1[Worker with the watch]
    W1 --> H[Handler]
    W1 -. busy requests .-> W2[Other workers]
    W2 -. no next request .-> Q
    D[Watchdog] -. passes the watch on .-> W2
```

- **Threads.** `workers` scoped tasks, 8 by default. Each holds a thread while it serves, so [the runtime's thread limit applies](../src/blood/README.md#how-many-workers-can-i-ask-for) to requests served at once: 189 on four CPUs, and never more than 1,024. A connection between requests [needs none](../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection), so 512 can stay open by default and up to 16,384. A slow request [needs none either](../spec/CONNECTIONS.md#what-if-the-request-itself-is-slow), unless the handler reads the body in its own loop. A handler can also [take its upload in pieces](../spec/CONNECTIONS.md#what-if-a-handler-reads-its-upload-as-it-arrives) and [make its reply in pieces](../spec/CONNECTIONS.md#what-if-a-handler-makes-its-reply-as-it-goes) and hold no thread while the client is slow. [room.blood](../src/blood/room.blood)
- **Parsing.** The compiler tracks which functions may touch the network or the clock. Tests replace the network with a scripted one, so parser tests need no socket. [head.blood](../src/blood/head.blood)
- **Connection life.** One worker at a time watches every connection, accepts clients and serves what it finds. When its handler blocks, a watchdog passes the watch on. After a large reply a worker [stays with its client](../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection) for up to 5 ms. When the listener is full and a client is queued, the next worker to finish a request [says so in its reply and leaves](../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first). Otherwise the watch checks for unread bytes on the oldest eligible idle connection, refills one slot and [checks demand again](../spec/CONNECTIONS.md#what-waits-when-the-listener-is-full) before retiring another. A [model](../tla/Watch.tla) checks that no request is forgotten between two workers and that a stop is noticed while every handler blocks.
- **Handlers** run on the worker. Streaming responses use callbacks.

## Native Rattle

```mermaid
flowchart LR
    L[Listening socket] --> E[One epoll set]
    Q[Quiet connections] --> E
    E --> T1[Worker thread 1]
    E --> TN[Worker thread N]
    T1 -. no next request .-> Q
    K[Calling thread] -. closes what waited too long .-> Q
    T1 --> H[Handler]
```

- **Threads.** A fixed pool, 8 by default and up to 1,024. A request blocks its thread from the moment it is complete until the client stops taking the reply. A handler that [makes its reply in pieces](../spec/CONNECTIONS.md#what-if-a-handler-makes-its-reply-as-it-goes) can release the thread when its framed piece fits the listener allowance. So can one that [takes its upload in pieces](../spec/CONNECTIONS.md#what-if-a-handler-reads-its-upload-as-it-arrives). A handler that reads its upload in a loop starts earlier, at the end of the head, and keeps its thread. A connection between requests [needs none](../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection), and neither does [a request that arrives slowly](../spec/CONNECTIONS.md#what-if-the-request-itself-is-slow), so 512 can stay open by default. [room.rs](../src/rattle/src/room.rs)
- **Pending writes.** Like the [nginx write filter](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_write_filter_module.c#L295-L350), Rattle saves a cursor so another connection can progress. Its [listener allowance](../src/rattle/README.md#sizing-pending-responses) counts the full framed piece separately from upload reservations. We read nginx’s [keepalive checks](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/http_keepalive.t#L92-L97). The [Rattle test](../bench/rattle/writer_reuse/#how-much-room-does-a-piece-need) also requires the reused connection to finish before the other writer times out.
- **Idle reads.** An empty input buffer normally gets [one receive capped at 100 ms](../src/rattle/src/phase.rs). A prompt request saves one system call compared with polling first. Then the connection waits in the epoll set for the balance. If no other worker is free it goes there at once. Buffered successors skip both waits. A signal, the first byte and the rest of the head spend one deadline. [Go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L2290-L2331) can also release empty buffers and start a new header deadline after probing. Rattle keeps the buffers and has one deadline for the wait and the head together. We read Go’s [idle timeout test](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L5906-L5958) and [reuse test](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L8372-L8436). Our [reuse experiment](../tests/library/IDLE-FIN.md) checks before and after expiry. [Read traces](../tests/library/README.md#why-did-the-next-get-have-no-reply) distinguish interruption, EOF and terminal errors.
- **Parsing.** Nine small components, such as line endings, framing and the coding chain, carry contracts that the Rattle compiler proves before it produces a binary. The rest is ordinary code that calls them. [message.rs](../src/rattle/src/message.rs)
- **Connection life.** When the listener is full and a client waits, the next worker to finish a request [says so in its reply and leaves](../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first). A worker that accepts a client beyond `max_connections` holds it. If no reply makes room within 50 ms, the calling thread closes the single longest-idle connection. Each connection has a second descriptor so another thread can end its blocked read. During stop, the caller [rechecks active workers](../spec/SHUTDOWN.md#why-can-a-drained-listener-still-wait-for-grace) when it retires the last quiet connection. A handler still running keeps the rest of its grace period. Like [Go’s shutdown loop](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3533-L3557), Rattle tracks active connections through shutdown. Its [admission count](../tests/server/shutdown/quiet/transfer/) still includes an upload between a waiting seat and a worker, even when both look empty.
- **Handover.** A [supervisor-owned listener](../src/rattle/README.md#serving-a-socket-opened-by-a-supervisor) shares the epoll set with the connections. A lock orders nonblocking accept against stop. Response and upload I/O stay outside that lock. Like [Go and Kestrel](../spec/ACTIVATION.md#how-does-the-host-pass-a-socket), the host can supply an existing TCP socket. The Rattle adapter currently needs Linux x86-64 and a nonblocking handle. The queue survives a worker change. Already accepted connections stay with their generation.
- **Handlers** run on the worker thread and block it. A handler can [send Early Hints](../src/rattle/README.md#sending-early-hints) before its final response. Each step after a hint also runs on that worker. A streaming handler can also [reply while the upload is still arriving](../src/rattle/README.md#replying-during-an-upload). The producer runs on the same worker, so its reads and writes take turns.
- **Who owns a switch during shutdown?** [Go's Shutdown](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3466-L3474) leaves hijacked connections to their owners. Its [shutdown test](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L6023-L6053) waits for a stop signal inside a running handler. We used that ordering in [two Upgrade cases](../tests/library/README.md#how-did-each-exchange-end). Rattle keeps the worker responsible through the protocol callback. Once it observes stop it declines a new switch. This gives the host one place to observe completion but leaves fewer workers for HTTP while upgraded connections stay open. We read the Go sources and ran the Rattle cases.

## Plain C on Linux

| Decision | C# | Blood | Native Rattle | C17 |
|---|---|---|---|---|
| Default connection slots | 128 | 512 | 512 | 512 |
| Waiting between requests | Asynchronous | Shared readiness | Shared epoll | Shared one-shot epoll |
| Request head | 8 KiB line, 64 KiB section, 100 fields | Same | Same | Same |
| Handler execution | Depends on handler | Worker | Worker | Worker, eight by default |

The [C listener](../src/c/core/listener.c) assigns the listening socket and
deadline scans to the calling thread. Workers share one epoll set for
accepted sockets. A seat and turn identify each event across descriptor
reuse. A worker saves the cursor before yielding a partial read or write.
A slow peer keeps a slot and its buffers. A blocking callback also keeps
one worker. Like [nginx](../spec/CONNECTIONS.md#what-do-production-servers-bound-by-default),
the listener bounds concurrent connections. The default slot count alone
says little about memory use. Each buffered request can retain up to 16 MiB
of body storage through its final write. The listener reserves up to
128 MiB across requests and separately allows 128 MiB for waiting reply
payloads. An optional per-address limit counts each accepted socket
until teardown, folding IPv4-mapped peers into IPv4 and grouping native
IPv6 peers by /64. Stop closes admission and gives all validated requests
one shared grace period. A handler doing long-running work must check
`wl_cancelled`. The library joins all workers before returning.
A synchronous upload handler holds a worker through its reads. It may
[transfer the remaining upload](../src/c/README.md#replying-during-an-upload)
to a callback. After transfer, reads and writes alternate on the connection.
Both wait in epoll under the earlier of the body and write deadlines.
This lets a worker serve another socket while the upload is paused. A response
producer supplies at most 8 KiB at a time. Between producer calls a slow
socket waits in epoll. Under pressure the listener can retire the oldest
idle peer after 250 ms. It checks for a queued byte first. The
[server starts that clock at its write](../src/c/README.md#when-did-the-idle-clock-start).
Neither WireLab nor nginx can see when the client application reads a reply.

nginx 1.31.12 [defaults the minimum to zero](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_core_module.c#L3990-L3995).
A connection can [enter the reusable queue immediately](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L3549-L3564).
When at most one slot in sixteen is free, nginx can
[reclaim several connections](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_connection.c#L1405-L1444).
Its [minimum keep-alive interval](https://nginx.org/en/docs/http/ngx_http_core_module.html#keepalive_min_timeout)
is configurable. WireLab C gives an idle peer a longer minimum by default
at the cost of making a new client wait when every slot is taken.

A [103 continuation](../src/c/README.md#sending-early-hints) runs on
a worker after a successful flush. The first hint starts the write clock
for the whole chain through final output. HTTP/1.0 still runs the callback
and charges the proposal against the limit, without writing a 103.
The listener hands a selected Upgrade or local CONNECT to a synchronous
owner only after the switching response reaches the socket. Buffered
bytes go to the new owner first. Returning closes the connection.

The [reader checks](../src/c/README.md) combine generated Lean decisions,
CBMC and Frama-C Eva. Those results cover the stated reader inputs and
assumptions. Socket schedules and TSan exercise the separate ownership
rules in the listener. The C port has no client or TLS implementation.

### How much memory does a C connection reserve?

Since [e3684a36](https://github.com/davidfowl/wirelab/commit/e3684a36),
a quiet C connection uses an 80-byte slot in the listener on Linux
x86-64. The slot retains the descriptor, address key, event generation,
start of the current head deadline and remaining request count. Its
session pointer is null. The first readable event attaches a session.
A partial message, pending output or buffered successor keeps that
session attached. Between requests a worker can keep one spare session
and returns any additional spare to the allocator.

For 1,024 slots and eight workers, the slots take 80 KiB and the worker
caches can hold another 1.62 MiB. In the worst case every socket is
active and needs its own session too. Kernel sockets, allocation overhead
and payloads are separate. The [ownership test](../src/c/tests/test_quiet.c)
checks the transfer between sockets and prints both structure sizes.
The [C# heap study](../bench/deployment/heap/sustained/parked/live/)
also found that quiet connections released their input buffers.

At [2419650f](https://github.com/davidfowl/wirelab/commit/2419650f)
with GCC 14.2 on Linux x86-64, each configured seat took 64 bytes.
Accepting a socket allocated a further 211,880 bytes for its
[session](../src/c/core/listener.c). That session kept its buffers while
waiting for the next request. Of those bytes, 67,360 hold the request
head, 70,432 hold body state including trailers and 65,537 hold the
response head. These three amounts are part of the same
[connection](../src/c/core/connection.h). The transport also keeps an 8 KiB
input buffer. The separate payload budgets above exclude these costs.

At 1,000 live sessions that works out to about 202 MiB of session
storage before payloads. Pages can remain untouched. Compare that
calculation with proportional set size (PSS) in the
[scale measurements](../bench/scale/README.md#measure-the-c17-port),
which counts resident pages and apportions shared pages across processes.

## What keeps a live stream open?

The [same application](../examples/live) publishes one message at a time. A subscriber has its own event counter. Each connection consumes one slot, including while the subscriber waits. Eight event streams on an eight-slot listener leave no room for a publisher. Reserve headroom for polls and updates when choosing the slot budget.

| Host | While waiting between events | When the operator requests stop |
| --- | --- | --- |
| [C#](../examples/live/csharp/Program.cs) | An asynchronous delay releases the thread. The producer awaits writes and flushes. | A linked token wakes the delay. The producer returns so the writer can send its last chunk. |
| [Blood](../examples/live/blood/main.blood) | A scoped task waits on a flag. Duplex mode budgets a second carrier per slot. | The host signals the event wait and any outstanding polls. |
| [Native Rattle](../src/rattle/examples/live.rs) | Each stream holds a worker. A condition variable releases the message lock during the wait. | The host changes the stop flag under the lock and wakes all waiters. The echo sample alternates on its worker. Producers can opt in to one [scoped writer](../src/rattle/src/duplex.rs) per connection. |

The [live workload](../bench/live) checks the terminal chunk independently of the listener outcome. All three drained successfully after a short stream. Each also reported a successful drain after a continuously reading client had already seen its stream cut short by the absolute write deadline. A stopped listener can tell us that no work remains. It cannot tell us whether an earlier response finished.

## How does this compare with the servers we study?

"Same" means we follow the same idea. "Behind" means the production server does more.

**Two designs can be compared before either is built.** [designs.vigil](../vigil/models/designs.vigil) states a thread per connection and an event loop as facts about who holds a thread and when, and runs the same clients against both. A connection that is only thinking keeps its thread in the first and costs a table entry in the second. One request that needs a long time on a processor delays nobody else in the first and everyone behind it in the second. That is a model of the two ideas. It says nothing about how our servers or the production ones perform.

**We do not aim to accept everything they accept.** Production servers usually keep reading odd input for old clients. We refuse it by choice, because of its history in published CVEs. [What we refuse, and why](../spec/NOT-SUPPORTED.md).

| | Production servers | Ours | Verdict |
|---|---|---|---|
| Threads | nginx runs an event loop per worker process. Kestrel is asynchronous. Go starts [a goroutine per connection](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3803). | C# is asynchronous, and on Linux one thread waits for sockets and serves them. Blood and Rattle use a thread per request in progress. | C#: same idea as nginx, with a second thread for handlers that block. Far less tested. Blood and Rattle: **behind**. Quiet connections, slow requests and slow readers are cheap, and so are [uploads taken](../spec/CONNECTIONS.md#what-if-a-handler-reads-its-upload-as-it-arrives) and [replies made](../spec/CONNECTIONS.md#what-if-a-handler-makes-its-reply-as-it-goes) in pieces. A handler that reads or writes in its own loop, or waits for events, holds one of their threads. |
| Connections at once | [nginx and Apache have admission limits. Kestrel, Go and Node need deployment choices.](../spec/CONNECTIONS.md#what-do-production-servers-bound-by-default) | C# defaults to 128 slots. Blood and Rattle default to 512 connections with eight requests at a time. | These are configuration limits. Sustained capacity needs a workload and a measured latency budget. |
| Head limits | Kestrel: [8 KiB line, 32 KiB head, 100 fields](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/KestrelServerLimits.cs#L23-L33). nginx: [four 8 KiB buffers](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_core_module.c#L3630-L3634). Go: [1 MiB](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1022). | 8 KiB line, 64 KiB head, 100 fields. | Different byte and field budgets. |
| Line endings and ambiguous framing | Each has accepted a bare LF or a conflicting length at some point, and several CVEs came from that. | Rejected in all three, from one proved table. | **Stricter.** The cost is that a sloppy but harmless client is refused. |
| Empty labels in a host name | nginx refuses [two dots in a row](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L2386-L2391) and a host that is only a dot, and accepts a leading dot. Go checks only the characters. | A leading dot or two dots in a row get 400, in `Host` and in an absolute-form target. One trailing dot is kept. | **Stricter than nginx by the leading dot, stricter than Go.** The nginx test inputs get nginx's answer from all three. |
| `Transfer-Encoding` forms | [Go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer.go#L634-L646) and [nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L2057-L2059) take one line holding exactly `chunked`. The RFC allows several lines and empty list elements. | One line only. `chunked,`, `,chunked`, an empty line and a second line all get 400. Other codings on the one line get 501. We accepted the empty elements until December 2026. | **Same as Go and nginx.** |
| Empty lines before a request | nginx [skips any number](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_parse.c#L149-L154). The RFC says a server should ignore at least one. | [Exactly one CRLF is skipped](../spec/FRAMING.md#why-skip-exactly-one-empty-line-before-a-request) in all three. | Same as the RFC asks, and bounded where nginx is not. |
| A request line past the limit | nginx and Kestrel send [414](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L1255-L1262). Go sends [431](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L2176-L2182). | 414 when the target is too long, 501 when the method is, 400 when the line was malformed before the limit. | **Same as nginx and Kestrel for a long target.** Closer to RFC 9112 §3 for a long method. |
| A field that should appear once | nginx refuses a repeated `Content-Length`, `Authorization` and conditional fields. Go refuses a repeated `Content-Length`. | A repeated `Content-Length`, `Authorization` or `Proxy-Authorization` is refused. Repeated conditions are [handled as the RFC says](../spec/FRAMING.md#repeated-fields-we-still-accept). | Same on the fields that decide framing and identity. More permissive than nginx on conditions. |
| Our clients: an unasked reply on a kept connection | Go [reads an idle connection all the time](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport.go#L2076-L2095) and nginx [peeks when it becomes readable](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_upstream_keepalive_module.c#L414). Both then close it. | [All three clients look at the socket](../spec/CONNECTIONS.md#what-if-the-peer-sends-a-reply-nobody-asked-for) before each request after the first, and close if anything is there. | Same at the moment of sending. **Behind** in between, because an idle connection stays open until its next use. |
| HTTP/1.0 clients | Go, nginx and Kestrel serve them, and nginx and Go can keep such a connection alive. | [Served](../spec/START-LINES.md#http10-clients) with one reply and a close, never chunked. | Same for one request at a time. **Behind** on HTTP/1.0 keep-alive, which we do not offer. |
| Our clients: forward proxies | Go reads an HTTP/1.0 reply and [keeps the connection if it says `keep-alive`](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer.go#L788-L804). | Requests, logins and tunnels work [through Squid, Apache and Tinyproxy](../comparison/forward_proxies). An HTTP/1.0 reply is read and the connection closes. | **Behind** on HTTP/1.0 keep-alive, and the caller sets the proxy up itself. |
| Forwarding a request to another server | Go has `ReverseProxy` and nginx `proxy_pass`, both long in use. They pass on trailers, balance and speak TLS. | A first version in all three. [The rules](../spec/PROXY.md) and what it lacks. | **Behind** in features and in use. **Stricter by choice:** it refuses an unclear reply, never sends a request twice unless told to and drops every forwarding field of a client unless told otherwise. **Same** when a client leaves: the exchange ends, though we look once a second and they learn it at once. |
| Early Hints (103) | nginx [skips the 103 below HTTP/1.1](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_header_filter_module.c#L646-L648) and writes every field in the request's output list. Go [flushes each 1xx head](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1306-L1320) with the handler's whole field map and has no HTTP/1.0 check in those lines. | [All four](../spec/EARLY-HINTS.md) send only Link fields, check the whole hint first, flush it before the handler goes on, and allow at most 16 interim replies per request. None is sent to HTTP/1.0. | Same idea, **stricter** on fields and count. None of ours has been run behind a proxy that forwards 103. |
| Replying during an upload | Go lets a handler [turn it on per request](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L516), and by default [first reads up to 256 KiB of the unread upload](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1522-L1536). | [All four](../spec/DUPLEX-RESPONSE.md) let a handler choose it per response. No last chunk goes out unless the whole upload was read. C#, the Blood listener and Rattle TCP can overlap one read with one write. C17 alternates bounded reads and writes through epoll. | Same per-request choice as Go. Rattle spends one extra thread and one TCP descriptor during [parallel I/O](../tests/server/duplex_progress/). No comparative throughput claim. |
| Chunk extensions | Kestrel [refuses every one unless a switch is set](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1ChunkedEncodingMessageBody.cs#L345-L362), in this newer source. With the switch it parses the grammar strictly. [Release 11.0.1](https://github.com/dotnet/aspnetcore/blob/v11.0.1/src/Servers/Kestrel/Core/src/Internal/Http/Http1ChunkedEncodingMessageBody.cs#L358-L409) accepts them and refuses only an unpaired CR or LF, its fix for CVE-2025-55315. Go and nginx skip them. | [All four servers reject request chunk extensions with 400](../spec/EXTENSIONS.md). Our clients still parse response chunk extensions. | **Same as the default in newer Kestrel source, stricter than Kestrel 11.0.1, Go and nginx.** C#, Blood and Rattle gave that default answer on its 19 test inputs. We read the newer code without running it, and [ran 11.0.1](../comparison/cve). |
| `https://` target on a cleartext listener | We make no claim about other servers here. | 421 and a close, as [RFC 9110 §7.4 asks](../spec/TARGETS.md#what-does-an-https-target-get). | **Strict by choice.** The cost: a gateway that forwards such targets gets 421. We have not run this behind a proxy. |
| 426 from a handler | nginx, Kestrel and Go leave the required `Upgrade` field to the application. nginx writes its own `Connection`. | [The library writes `Upgrade` and its connection option](../spec/HANDOFF.md#what-does-a-426-say), or sends 500 when no protocol is configured. | **Stricter.** A 426 never leaves without the field. **Behind** in reach: one protocol, and no `Upgrade` on other replies. |
| [Resource pressure](../spec/OVERLOAD.md) | [Envoy](https://www.envoyproxy.io/docs/envoy/latest/configuration/operations/overload_manager/overload_manager) can drain keep-alives and reject requests using resource monitors. [Kestrel](../spec/CONNECTIONS.md#what-waits-when-the-listener-is-full) can close an excess connection at accept. | [C#](../src/csharp/PressurePublisher.cs), [Blood](../src/blood/pressure_publisher.blood) and [Rattle](../src/rattle/src/admission.rs) read a host-published decision once at HTTP admission. All keep fixed limits. Blood and Rattle carry the drain decision across worker changes while an upload waits. The option is off by default, and in [our first measurement](../bench/overload) of C# and Blood it delivered less than fixed limits did. | Like Envoy, separates draining from refusal. Behind on built-in monitoring and deployment evidence. The TCP backlog can still fill before HTTP admission. |
| [Per-address admission](../spec/CONNECTIONS.md#can-one-address-take-all-the-slots) | nginx [limits a shared key during preaccess](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_limit_conn_module.c#L766-L772). | Optional per-listener limit on IPv4 peers and IPv6 /64s. C# and Rattle count live keys under a lock. Blood scans one cell per worker under a mutex. All release the lock before socket I/O. | Earlier coverage of idle sockets and incomplete heads. Behind nginx on key selection and sharing across processes. |
| A reply that the client stopped taking | nginx closes in the ordinary way unless [`reset_timedout_connection`](https://nginx.org/en/docs/http/ngx_http_core_module.html#reset_timedout_connection) is on. | C#, C17, native Rattle and [Blood hosts that lend the call](../src/blood/#resetting-an-abandoned-reply) [reset abandoned replies](../spec/TEARDOWN.md#what-if-we-give-up-on-a-reply) on Linux. The kernel can discard queued output immediately. | These paths match nginx with the option on. Blood makes each host choose, and our store and examples choose the reset. |
| Idle clients on a full listener | nginx [drains old idle connections](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_connection.c#L1405-L1427). Our Go adapter queues excess clients and capped Kestrel closes them. | We first [announce closure in a reply](../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first). With eight slots and 16 clients, all three served everyone in [both trials](../tests/server/admission/handover/comparison/). With nine clients, [Rattle had two unanswered reuses](https://github.com/davidfowl/wirelab/issues/309). | At 16 clients, better coverage than capped Go and Kestrel, which each left eight unserved per run. Fewer interrupted reuses than nginx (0 vs 57), behind on longest first wait (550–582 vs 51 ms). At defaults with 256 clients, Blood left 231 unserved across two runs. |
| Deadlines | [Go defaults to no head deadline. Kestrel and Node enable one. nginx can rearm the body timeout.](../spec/CONNECTIONS.md#what-do-production-servers-bound-by-default) Three Node.js CVEs came from a timeout that progress could renew. | One deadline per phase, with the arithmetic proved. Progress cannot renew it. Only body content moves the body deadline, by one second for every 64 KiB. | Same as the fixed versions for a head. For a body see the next row. |
| Clients that stall mid-request | nginx gives a request head [60 s](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_core_module.c#L3628-L3629) and a body [60 s between reads](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request_body.c#L436-L439), with no total. Apache gives a head 20 s, up to 40 s, and a body [20 s plus one second for every 500 bytes](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/modules/filters/mod_reqtimeout.c#L35-L40), with no cap. Kestrel wants an average of [240 bytes a second after 5 s](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/KestrelServerLimits.cs#L353-L366), with no cap. Go has one fixed total for the request, [off by default](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3258-L3266). | 10 s for a head. A body gets [30 s plus one second for every 64 KiB received](../spec/TEARDOWN.md#how-long-may-an-upload-take), so at most 286 s at the 16 MiB limit. | **Stricter on time, less tolerant of slow links, behind on capacity.** A trickled body is cut off at 30 s. The same 16 MiB can hold a connection for over nine hours in Apache and nineteen in Kestrel. In return an honest 16 MiB upload needs about 0.47 Mbit/s here, which those servers do not ask. A streaming handler in C# also stops at its own 30 s limit unless the host raises it. We have far fewer slots, so a slow attack needs fewer connections. We decided not to free such slots under pressure ([#77](https://github.com/davidfowl/wirelab/issues/77)); neither nginx nor Apache does. |
| HTTPS, HTTP/2, compression, access logs | Built in. | [HTTPS in the clients](../spec/TLS.md), on Linux x64. In Rattle it is an option. Nothing else. | **Behind.** For a server a proxy stands in front. HTTPS for the servers is planned. The rest is out of scope so far. |
| Years of real traffic | Decades. | None. | **Behind**, and no test replaces it. |

We read the cited code at the pinned commits. We did not run those projects' tests for these rows. The statements about nginx's event loop and Kestrel's asynchronous design come from their documentation, not from code we read here.

## Are ours more secure or faster?

**Not shown, and we should not say so yet.** [The security matrix](../evidence/SECURITY-MATRIX.md) puts all seven servers beside each other on the same questions, with a source for each cell. We are **ahead** on strict parsing and default deadlines, the **same** as nginx when full, and **behind** on slow streams, TLS and real traffic. On [our tests for 11 published CVEs](../comparison/cve) nginx, Kestrel, Go and Node hold up too, so that is no lead.

What we can say about security:

- The parser is stricter than the servers above on the inputs behind request smuggling. That removes a class of bug by refusing the input. It is a design choice, not a measurement.
- All four servers use generated framing and reuse tables. The [C17 checks](../src/c/README.md#what-the-proof-establishes) distinguish the Lean decisions from the C code that supplies their inputs.
- Of [24 published CVEs](../evidence/CVE-TESTS.md) we track, each has a test and an altered build that the test catches. For two in ASP.NET Core the advisories confirm no cause, so those tests use the inputs of Kestrel's own tests. One rule, behind two of them, is [proved from the wire to the handler](../evidence/HEAD-PATHS.md) in C#. The list was chosen by hand and is not complete. [#70](https://github.com/davidfowl/wirelab/issues/70) to [#74](https://github.com/davidfowl/wirelab/issues/74) widen it and run each test on every server.
- Small code helps. Each server is a few thousand lines with no HTTP dependency. It also means features that production servers harden for us, such as TLS, are missing.

What we can say about speed:

- On [four-sender store runs](../bench/scale/README.md#how-many-workers-help-with-four-senders), one C17 worker beat nginx on small replies across 1,000 sockets. One nginx process led all three C17 pool sizes at 64 KiB. These short runs shared four CPUs with other jobs.
- In [matched runs](../bench/paired/reader), C# used less CPU than Kestrel in 24 of 24 pairs for small replies, and allocated about three times as many bytes. Kestrel does much more per request.
- The C# library is compiled with [.NET runtime async](../bench/csharp/runtime_async), still a preview feature. It cut server CPU per GET by 5 to 15% against generated state machines. With 16 connections and inline completions, throughput fell about 6% and p99 rose. The comparisons with other servers on this page were made before that change.
- Beside the others, on one small GET with a long warmup ([runs at 5d97877](../bench/history/RESULTS.md#2026-12-26-batch6-warm-4), medians of seven trials, four clients):

  | Server | Req/s | CPU µs per GET | p99 µs | Peak MiB |
  |---|---:|---:|---:|---:|
  | nginx | 61,322 | 13.3 | 143 | 3.3 |
  | Rattle | 59,481 | 17.5 | 155 | 1.4 |
  | Blood | 59,154 | 18.5 | 163 | 3.5 |
  | Go | 52,379 | 27.4 | 228 | 14.5 |
  | Node | 44,868 | 22.3 | 234 | 69.1 |
  | C# | 32,571 | 53.6 | 461 | 76.3 |
  | Kestrel | 24,191 | 77.1 | 638 | 71.8 |

  - Blood and Rattle are **the same as** nginx on throughput and **behind** it on CPU, by about a third, and slightly on p99. They are **ahead of** Go.
  - C# was **behind** Go in that run, at about twice Go's CPU, because [.NET handed work between threads](../bench/csharp/threadpool). Since [#295](https://github.com/davidfowl/wirelab/issues/295) it no longer does on Linux. See the next item.
  - The clients ran on the same four CPUs, so they limit the fastest servers. CPU per request says more than requests per second. nginx answers from a configured `return`, and the others run a handler.
- [Large replies and many connections](../bench/scale), measured on the same kind of machine:
  - **On hosted machines:** sixteen runs in CI, on three machines each, count a lead only when every round on every machine shows it. In [the latest](../bench/scale/README.md#all-servers-at-c4aa66c7-with-c17s-new-reply-ending), in [the](../bench/scale/README.md#all-servers-at-fb565d2a-after-the-change-to-how-a-reply-ends) [six](../bench/scale/README.md#all-servers-at-d2e3bd47-with-the-reset-in-every-blood-program) [runs](../bench/scale/README.md#all-servers-at-603fbe4d-after-the-tenth-candidate) [that](../bench/scale/README.md#all-servers-at-1b9c934e-the-sixth-release-candidate) [came](../bench/scale/README.md#all-servers-at-f3ab9f60-after-the-shutdown-fixes) [before](../bench/scale/README.md#all-servers-at-da920115-with-an-intel-machine-again), in [an eighth](../bench/scale/README.md#all-servers-at-75667cb5-the-second-release-candidate), which had only AMD processors, and in [the](../bench/scale/README.md#all-servers-at-4884ec8d-after-the-fixes-from-the-four-hour-soak) [eight](../bench/scale/README.md#all-servers-at-c82c42b1-on-three-other-processors) [earlier](../bench/scale/README.md#all-servers-at-6cfa5836-with-fewer-clock-reads-in-rattle) [runs](../bench/scale/README.md#all-servers-at-40bdc53f-with-faster-header-scans) [that](../bench/scale/README.md#all-servers-with-a-browsers-headers-at-7baaac8d) [came](../bench/scale/README.md#all-servers-on-three-hosted-machines-at-b1ab0552) [before](../bench/scale/README.md#all-servers-on-three-hosted-machines-at-f1bed81e-with-native-rattle) [it](../bench/scale/README.md#all-servers-on-three-hosted-machines-at-ef9522b3), Rattle and Blood are **ahead of** one nginx process on throughput and CPU for small replies and with 100 or 1,000 open. So is C#. The exceptions are single rounds on a Xeon 6973P-C: two of 240 for Rattle on CPU, by up to 7%, and three for C# on throughput, by up to 4%. Rattle was native in the last fifteen. The last thirteen also send the headers of a browser. There all of ours are **ahead** on throughput, and C# and Blood on CPU, except for one round of 195 in which Blood was level on both. Rattle was 15% to 19% behind on CPU on a Xeon 6975P-C, then level there, and has since stopped reading the clock twice per header line. In the eleven runs since it is **ahead**, at 0.65 to 0.98 times nginx, on thirty-two of thirty-three machines. On a Xeon 6973P-C it is **about the same**, at 0.89 to 1.06. C17 is **behind** on CPU. Rattle and Blood are **ahead** on throughput at 64 KiB. CPU for large replies from memory depends on the processor. On an Intel Xeon 6975P-C ours are slightly **behind** at 64 KiB, by up to 23%, or 39% for Blood, and well **behind** at 1 MiB, at 1.5 to 2.5 times nginx's CPU. On a Xeon 6973P-C that is 1.3 to 2.2, on a Xeon 8370C 1.1 to 1.7, and on a Xeon 8573C 1.3 to 1.7. On an AMD EPYC 7763 Blood and C# are about **the same** or ahead, but **native Rattle at 1 MiB is behind**, at about 2.4 times nginx's CPU, because [content and head meet badly in memory](../bench/scale/README.md#why-is-native-rattle-slow-on-one-processor) when the head is as short as here. On an EPYC 9V74 it does as well as Blood, and on an EPYC 9V45 both serve twice as much as nginx for less CPU. nginx [sends files without copying them](../bench/scale/README.md#what-is-sendfile-worth-to-nginx), which halves its CPU or better on most machines. Ours can [do the same](../spec/CONNECTIONS.md#can-a-handler-reply-with-a-file) since #417, except C17. At 1 MiB [from a file](../bench/scale/README.md#what-does-replying-with-a-file-save-in-all-three) all three are **ahead of** nginx on throughput in every round on eighteen machines. On CPU Blood is slightly **ahead**, at 0.77 to 1.08 times nginx, and Rattle and C# are about **the same**, at 0.78 to 1.16 times. At 64 KiB a file mostly takes them more CPU than nginx, even [with head and file in one packet](../bench/scale/README.md#what-does-one-packet-for-head-and-file-save), and memory mostly serves better. On [three Intel machines](../bench/scale/README.md#files-on-intel-and-on-amd) C# was level with nginx on CPU there or slightly **ahead**, and Rattle was 4% to 8% **behind**. The lines below come from one machine, and most of them from 28 December 2026. Where they disagree with the hosted machines, trust those.
  - **64 KiB and 1 MiB replies:** In the [run of 28 December](../bench/scale/README.md#all-servers-at-2b71bc0e-with-separate-reply-limits-and-a-cheaper-date) Rattle and Blood are **ahead of** nginx on throughput at 64 KiB, with one process or four. C17 is **ahead of** one process and **the same as** four. C# is **the same as** one process. On CPU there Rattle is slightly **ahead of** one process, at 15.4 µs against 17.3, and was level in the run before. Blood at 19.2 and C# at 19.7 are slightly **behind** it, and C17 is **behind** at 30.4. Blood makes [one more system call](../bench/scale/README.md#why-blood-spends-more-on-64-kib-than-rattle) per reply, because its library has no read with a time limit. At 1 MiB Rattle, C17 and Blood are **ahead of** every other server we measured on throughput. On CPU C17 is **ahead of** them all, and Rattle and Blood are **ahead of** all but Node, with which they are **the same**. Rattle and Blood send stored content without a copy ([Rattle](../bench/scale/README.md#rattle-without-a-copy-of-stored-content), [Blood](../bench/scale/README.md#blood-without-a-copy-of-stored-content)). C# is **ahead of** both nginx setups there on throughput. On CPU it is **ahead of** one process, in every round of that run, and with Native AOT also of the one before. All four are well **ahead of** Go at 64 KiB.
  - **[Active and quiet connections with Hyper](../bench/scale/hyper/)** at 7780e93a. With 1,000 active clients Hyper used 9.39 µs per GET, Blood 10.74, native Rattle 11.33 and C# 18.67. With 10,000 quiet sockets Rattle held 3.83 MiB of process memory, Blood 5.73, nginx 10.97, C# 77.28 and Hyper 102.86. On fresh connections C# cost 300.56 µs per GET against nginx’s 42.57. Even identical nginx launches differed by 3.86× on active p99 in one paired round. [#9](https://github.com/davidfowl/wirelab/issues/9) needs sustained arrivals from a separate machine.
  - **[1,000 clients released together](../bench/scale/workers/)** gave Blood less CPU per GET than single-process nginx, four-worker nginx and Go in all five paired rounds. Both four-worker runs served more GETs per second. With 10,000 quiet sockets Blood held 5.73 MiB of process memory, against 10.98 for single-process nginx and 200.70 for Go. These trials left 24 spare slots. See [the separate tests at capacity](../tests/server/admission/handover/window/).
  - **1,000 open connections:** In the [run of 28 December](../bench/scale/README.md#all-servers-at-2b71bc0e-with-separate-reply-limits-and-a-cheaper-date) C# with Native AOT is **ahead of** one nginx process on throughput and CPU in every round, as in the run before. Blood is **ahead** on CPU in every round and on throughput in four of five. Rattle is **ahead** on both in four of five. C# without AOT is **the same**, at 17.1 µs against 15.5. It led in every round of the run before and was level in the one before that. C17 is **behind** on CPU, at 29.4 µs, and slightly **ahead** on throughput. With 100 open C# is **ahead of** nginx on both, and Blood on CPU, in every round of both runs. Rattle is **ahead** on CPU, at 13.1 µs against 16.2. Rattle, Blood and C17 hold 2 to 3 MB, where nginx needs 4 and 9. That holds for clients that rest between whole requests. Slow requests and slow readers need no worker either. Nor does a handler that [takes an upload](../spec/CONNECTIONS.md#what-if-a-handler-reads-its-upload-as-it-arrives) or [makes a reply](../spec/CONNECTIONS.md#what-if-a-handler-makes-its-reply-as-it-goes) in pieces. A handler that reads in its own loop or waits for events does, and there Rattle and Blood are **behind**.
  - **Requests per connection:** C#, Blood and Rattle carry 1,000, **the same as** nginx. Go and Kestrel set no limit. It was 100, and the change [saved 4% to 16% of CPU](../bench/scale/README.md#what-did-the-higher-limit-change). C17 still closes after 100.
  - **Small replies:** In the run of 28 December Rattle and C# are **ahead of** one nginx process on throughput in every round, as in the run before. Blood is **ahead** in four rounds of five. On CPU C# is **ahead** in every round of both runs, at 10.8 µs against 15.7. Blood at 12.7 is **ahead** in four rounds of five, and Rattle at 13.3 in three. C17 is slightly **ahead** on throughput in four rounds and **behind** on CPU, at 26.9 µs, with its [default of eight workers](../bench/scale/README.md#how-many-workers-help-with-four-senders). A Rattle in which one worker serves what it finds [used 15% less CPU but answered 11% fewer requests](../bench/scale/README.md#should-one-rattle-worker-serve-everything-it-finds), so we did not adopt it. A [later run](../bench/scale/README.md#where-does-each-server-spend-a-request) on the same kind of machine disagrees: on 1 January nginx answered more of these than ours in most rounds. On every hosted machine ours lead.
  - **Where a request's time goes:** [mostly in the kernel](../bench/scale/README.md#where-does-each-server-spend-a-request). For 3 bytes all four of ours spend 2.7 to 3.5 µs in their own code, **behind** nginx at 1.8, and with a browser's headers each adds less than nginx does. In the kernel C# with Native AOT takes 4.0 µs and Blood 5.7, **ahead of** nginx at 6.4. Rattle takes 7.3, because a worker often sleeps in its read, and C17 takes 20.0, because its threads sleep and change processor most.
  - **C#, once .NET has compiled it:** with its [socket watch](../bench/scale/README.md#c-after-its-own-socket-watch) a small reply costs 13.0 µs of CPU instead of 37.7, a 64 KiB reply 23.0 instead of 55.1, and one of 1,000 open connections 15.3 instead of 47.5. In the [run of 28 December](../bench/scale/README.md#all-servers-at-2b71bc0e-with-separate-reply-limits-and-a-cheaper-date) it needs less CPU than one nginx process on small replies, at 10.8 µs against 15.7, and the same with 1,000 open. It is well **ahead of** Go and Kestrel.
  - **C# in its first second** is **behind** nginx by about two to four times on CPU as `dotnet run` starts it. Published [with Native AOT](../bench/scale/README.md#c-compiled-ahead-of-time) it is **ahead of** one nginx process on small replies from the start, in every round on 28 December, and **ahead of** Kestrel with AOT by about 65%. Once warm it is about as fast on small replies as without AOT. Without AOT a cold process can also [hold one request for more than a second](../bench/soak/README.md#what-does-a-cold-c-process-do), where Blood and Rattle stayed under 75 ms.
  - **Memory after large uploads:** Rattle now [gives large blocks back within half a second](../bench/soak/rattle/worker_recovery/ceiling), also while other uploads go on. After 200 waves of 4 MiB uploads it holds 3.7 MB, where it held 58. In ten minutes of mixed traffic it peaked at 79 MB, over our limit of 67. Blood holds about 55 with our test handler, and [only a setting of the host](../bench/blood/large_blocks) returns it. We have not measured the other servers this way.
  - **Memory for uploads in C#:** the server keeps [its own cleared blocks](../bench/csharp/uploads/#does-the-next-burst-find-its-blocks) between bursts and lets unused ones go within 20 seconds. It allocates 44% less than with .NET's shared pool in the release traffic. nginx gives a request's memory [back with the request](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_palloc.c#L46-L96) and has no collector to pay, so C# stays **behind** it here. We have not compared Kestrel or Go this way.
  - **An hour of mixed traffic** left C# and Blood [inside every memory limit](../bench/soak/README.md#does-quiet-memory-level-off). Over four hours C#'s growth slowed. Blood's went on until we set `MALLOC_ARENA_MAX=1`, because [glibc keeps freed memory](../bench/soak/README.md#why-does-blood-grow). With it, Blood ends level at 18.5 MiB. Native Rattle levels off at 65 MiB with 64 workers and peaked at 99, over its plan. With the 8 workers that we ship, the same traffic leaves 7 MiB and peaks at 38 in a short trial. In [four hours with 8 workers](../bench/soak/README.md#does-quiet-memory-level-off) all 324.8 million replies were right and Blood stayed level at 7.5 MiB. Rattle ended at 11.7 MiB and peaked at 45, 4 over its plan, so we now plan for more. The run also found two bugs in how requests wait for a busy worker, one in Blood and one in Rattle. Both are fixed. In [the repeat](../bench/soak/README.md#does-quiet-memory-level-off) Blood and Rattle kept every limit and all 243.9 million replies were right. C# failed a limit on its threads that was too strict for .NET's pool, and we changed that rule. C# still grows at rest, by 1.5 MiB in the last hour. [An hour](../bench/soak/README.md#does-quiet-memory-level-off) with the newest rule for abandoned replies kept every limit in all three, C# with Native AOT at about 20 MiB. Go took the same traffic on another machine and stayed level at 12 MiB, so C# is **behind** it here, and Blood is **ahead**.
  - **C# memory** is **behind** nginx and Go and **ahead of** Kestrel. With 1,000 open it holds [85 MB](../bench/scale/README.md#all-three-after-the-slow-client-and-buffer-changes), Kestrel 96, Go 40 and one nginx process 4. It held 130 before quiet connections gave their buffers back ([#296](https://github.com/davidfowl/wirelab/issues/296)). Built with Native AOT and the same server GC it [holds 34 MiB with 1,000 open and 7 with four](../bench/csharp/continuations) since the session waits for the next request itself, **ahead of** Go, and **ahead of** four-worker nginx with four connections but **behind** it with 1,000. The workstation collector with a small first generation [held 21](../bench/deployment/smallest) before that change.
- In both of those comparisons Kestrel used .NET's server GC and our C# server used workstation GC. Ours now [uses server GC too](../bench/csharp/collector). That takes 12% to 17% less memory with four connections and about 13% more with 1,000 open, with no clear change in CPU. The comparison of small GETs above is from before the change.
- Each of those runs lasted seconds, on loopback. Sustained load beside nginx and Kestrel is not measured. [#9](https://github.com/davidfowl/wirelab/issues/9) has the rest.
- [Our clients beside others](../bench/clients), one connection and one request at a time. CPU µs per small GET: Rattle 19, hyper 20, Blood 22, `HttpClient` 68, C# 70, Go 73. The last three overlap.
  - Rattle and Blood are **the same as** hyper on small requests and **ahead of** Go. On 64 KiB replies both take 30, slightly **behind** hyper at 27.
  - C# is **the same as** `HttpClient` on small requests and **ahead** on 64 KiB. With inline completions it takes 22, close to hyper, and is [still **the same as** `HttpClient` on small requests](../bench/clients#where-does-the-time-go-in-net). A process may turn that on if its callbacks never block.
  - C# peaks at 47 MiB with this repository's settings, **behind** Go at 13. Built with Native AOT and a small first GC generation it peaks at [9.8, **ahead of** Go](../bench/clients/memory#how-small-can-it-get).
- [Our client pools beside others](../bench/clients/pool), small GETs from up to 64 callers.
  - Blood and Rattle each have [a pool whose waiting requests hold no thread](../spec/CLIENT-POOL.md#how-does-a-request-wait-without-a-thread), beside the blocking one. C# never held one.
  - Every failure says [whether the request may have been sent](../spec/CLIENT-POOL.md#is-it-safe-to-send-again), and why it failed. Go and `HttpClient` keep the first to themselves.
  - A caller can allow [a second try of an idempotent request](../spec/CLIENT-POOL.md#can-the-pool-send-it-again) when a used connection ends in silence. Go does it unasked, **ahead** in convenience. Ours is off by default, **stricter by choice**.
  - All of them [stream uploads and replies](../spec/CLIENT-POOL.md#how-does-it-stream), **the same as** Go, `HttpClient` and hyper. A caller can [let a stream grow past 16 MiB](../spec/CLIENT-POOL.md#how-large-may-it-be). Ours limit content unless told otherwise, and Go does not, **stricter by choice**.
  - They [connect by host name](../spec/CLIENT-CONNECT.md) and try the next address beside a slow one. Each address is checked just before we dial it, if the caller sets a rule. A rule for public addresses comes with the library. Go has [a hook for such a check](https://pkg.go.dev/net#Dialer), `ControlContext`, and leaves the rule to the caller.
  - **HTTPS works in all three**, [on rustls](../spec/TLS.md) and one platform. In Rattle it costs the verdict, so it is an option. Go, `HttpClient` and hyper have it everywhere, so all three of ours are **behind**. Ours is **stricter** than [Go](../conformance/tls#what-did-each-library-need-from-us) and `SslStream` about a reply whose connection was cut.
  - [One client serves many hosts](../spec/CLIENT-HOSTS.md) with a limit for each host and one for all, **ahead of** Go, which limits a host and the idle connections but not all in use. In all three a waiting request can go [without a thread](../spec/CLIENT-HOSTS.md#how-do-they-differ), **the same as** a goroutine in Go.
  - With a connection for each of 64 callers, CPU µs per request: Blood async 7, Rattle async 9, Rattle blocking 15, hyper 16, `HttpClient` 17, C# 19, Blood blocking 23, Go 30. All of ours are **ahead of** Go, and the two async pools **ahead of** hyper. Blood async calls back on its own loop, which [spares it a step the others take](../bench/clients/pool).
  - With 1,000 requests waiting, C# peaks at 90 MiB, **ahead of** `HttpClient` at 112 and **behind** Go at 54. With Native AOT and a small first GC generation it takes [25, **ahead of** both](../bench/clients/pool#what-does-a-waiting-request-hold-in-c). Blood and Rattle async take 4.
  - With 64 callers on 8 connections: Blood async 9, Rattle async 13, hyper 20, `HttpClient` 24, C# 25, Go 28, Rattle blocking 30, Blood blocking 38. The two blocking pools are **behind** Go on CPU.
  - With one caller Rattle async takes 53, **behind** blocking Rattle (22) and hyper (26). Blood async takes 24.
  - C# is **about the same as** `HttpClient`. An earlier entry here had it behind Go, because .NET was [still compiling while we measured](../bench/clients/pool#why-did-net-look-slower-before).
  - With 1,000 requests waiting 100 ms each, Rattle async needs 2 threads and 4 MiB, Blood async 3 and 4, hyper 3 and 25, Go 6 and 55, C# 16 and 159 before the change above. Ours are **ahead of** hyper on CPU and memory, except C#. Blocking Rattle takes 1,001 threads, and blocking Blood ran only about 253 requests at a time.

The honest summary: these servers are small, strict and unusually well checked for their size. Whether that makes them safer or faster than nginx or Kestrel in production is the question the [burn-down list](https://github.com/davidfowl/wirelab/issues/1) exists to answer.
