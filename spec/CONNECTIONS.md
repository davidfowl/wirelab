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

A service slot covers one connection through teardown, including idle reads. Native Rattle can also hold one accepted peer awaiting a slot. The TCP listen backlog can hold pending connections outside this count. A successful handshake alone says nothing about HTTP progress.

* **Bound.** Never serve more than the configured number of simultaneous connections.
* **Progress.** For one waiting client eligible under the address policy with a complete valid request that fits the available body budget, if a slot is available or becomes available, the listener must eventually accept, dispatch and finish the response without requiring another client's release. Assume a functioning transport, runnable workers that receive CPU time, a terminating handler and a client that reads. No other clients compete for the free slot in this scenario.
* **At capacity.** A new request can wait while every slot is serving one. The address policy starts at accept, after any time in the listen backlog. If a connection is only waiting for its next request, all three listeners [close it](#what-if-idle-clients-hold-every-slot) and give the slot to the new client. In the older capacity test one occupied slot is released and the queued request must finish while the remaining clients stay connected.
* **Application state.** One connection owns its parser and buffers. Distinct connections may enter the handler concurrently. In the comparison store, once a PUT succeeds, a later GET on another connection must see the new bytes in the absence of intervening writes. The application owns synchronization. No store lock spans socket I/O.

### What waits when the listener is full?

Use the bounded TCP accept queue while every slot is busy. Keep active requests, uploads and responses in their slots under their existing deadlines. Reclaim eligible idle connections under pressure. Do not allocate a handler per queued peer.

* **Capacity.** [C#](../src/csharp/ServerOptions.cs) and [Blood](../src/blood/listener.blood) request a backlog of 128 by default. [Native Rattle on Linux](../src/rattle/src/shutdown.rs) requests 4,096. A host supplying C#'s listener chooses its backlog. The kernel sets the effective limit. When the queue fills, a further attempt can be retried, time out or fail before any HTTP exchange. A 503 requires a server that has accepted the connection.
* **Fairness.** A queued, eligible client must eventually get a turn if owners keep releasing slots, the listener continues running, workers run and the OS eventually offers that client for acceptance. Later arrivals cannot indefinitely displace a peer held by the server. [Vigil](vigil/README.md#when-does-the-waiters-clock-start) checks a finite FIFO example including overflow. It cannot guarantee the kernel's order or a wall-clock bound while every owner is active.
* **Time.** In the [Blood split workload](../tests/server/admission/handover/window/) eight clients keep all eight requests started. A ninth client waits for the first vacancy. Require **less than one second from that vacancy to a verified reply**, including accept and dispatch. Also report the entire wait from connection attempt and flag every one-second miss. When a slot is free, a peer is idle or the workload lacks that protection, the original end-to-end deadline still applies. No lost request is excused by either clock.

### Which measurements change a decision?

| Live observation | Reaction |
|---|---|
| All slots occupied and another client waiting | Give a finishing reply the chance to announce closure. Recheck for newly arrived bytes before retiring an idle peer. |
| Insufficient admission permits or buffered body bytes | [C#](../src/csharp/ServerApplication.cs), [Blood](../src/blood/application.blood) and [Rattle](../src/rattle/src/lib.rs) can reject the request with 503 before granting Continue. |
| Recent inline processing cost on the [C# Linux socket loop](../src/csharp/SocketWatch.cs) | Above about 50 µs per operation, share the rest of a batch with the thread pool after the first operation. A batch taking over 200 µs also triggers sharing. |

None of these policies tunes the connection limit from process memory, CPU utilization or tail latency. The [adaptive overload experiment](OVERLOAD.md) tests when new requests would be refused or given a closing reply.

### What do other servers do?

* **Apache event MPM** [pauses acceptance](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/server/mpm/event/event.c#L2384-L2402) when workers are busy or the connection threshold is reached, then [resumes](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/server/mpm/event/event.c#L2592-L2594). This is the closest example of leaving work queued.
* **nginx** [drains reusable connections](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_connection.c#L1405-L1445) when at most a sixteenth of the connection slots remain free. It targets an eighth of the reusable set, bounded to 1–32. If no slot is available it [closes the newly accepted socket](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/event/ngx_event_accept.c#L142-L151).
* **Kestrel** [applies a configured connection limit after accept](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Middleware/ConnectionLimitMiddleware.cs#L32-L53). Its [test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/ConnectionLimitTests.cs#L211-L255) expects a close without an HTTP reply. Its queue metric starts [after accept](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/ConnectionDispatcher.cs#L44-L68), so it misses time in the listen backlog.
* **Go** starts a goroutine per connection in the [standard server loop](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3772-L3804). That loop imposes no active connection cap.
* **Envoy** documents [feedback from resource monitors](https://www.envoyproxy.io/docs/envoy/latest/configuration/operations/overload_manager/overload_manager). One example samples every 250 ms, drains keep-alives at 92% of a heap budget and refuses new work at 95%. These are example settings. WireLab would need to measure recovery, refusals and reconnect costs before adopting such a policy.

These are source and documentation comparisons. We did not run the upstream tests here.

### What can a half-closed C# connection keep?

After sending FIN, keep the slot until teardown finishes. Late bytes may
still arrive. Discard them under one deadline measured from send shutdown
without dispatching another request ([RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)).

| Observation | Required action |
| --- | --- |
| Waiting for input | Wait with an empty destination and no rented discard array. |
| Readiness, even with a zero result | Rent one window and read with positive capacity. |
| A full window and more bytes already queued | The same reader may reuse that window. |
| Any other positive read | Return the window cleared before waiting again. |
| EOF, cancellation or failure | Settle the read before returning any lease. Dispose the peer. |

An empty receive queue decides when to give back memory. It cannot
establish EOF. A readiness report can be stale, so a positive-capacity
read may itself suspend with a lease. The [live check](../tests/server/drain_window/)
injects that event and cancels the pending read on both socket paths.
The [model](vigil/discard_window.vigil) checks ownership order. It
assumes the transport settles after cancellation.

### Must every slot start before the first handler?

**Every C# slot must register before the first accept.** The listener
must also own a task that waits for the entire pool. If setup fails,
the [startup rule](SHUTDOWN.md#when-is-a-listener-ready) preserves a
borrowed backlog for the next listener. No worker has to enter the OS
accept call before a different worker can begin serving a request.

[RFC 9112 §9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
orders responses on one connection. Our progress requirement also applies
to a borrowed listener with work already queued. With two eligible peers and
two free slots, a finite synchronous pipeline may run before the other peer.
There is no fixed number of callbacks or milliseconds by which the second
peer must run. If the first callback suspends asynchronously, the second
must be able to finish while the first remains suspended. A handler that
blocks its calling thread can still delay other work on a saturated pool.

The [startup checks](../tests/server/admission/startup) distinguish an
attempt to send, entry to the handler and receipt of a complete reply.
Stopping before the second accept leaves the unaccepted peer in the
[host's queue](ACTIVATION.md). Once stopping begins, the service promise
above no longer requires new admissions.

## Can one address take all the slots?

Suppose a listener has eight slots and an address limit of two. A has a keep-alive connection and an upload in progress. B has no connection yet.

```mermaid
sequenceDiagram
    participant A as Address A
    participant L as Listener
    participant B as Address B
    A->>L: First GET, keep socket open
    L-->>A: 200
    A->>L: Second connection, begin upload
    L-->>A: 100 Continue
    A->>L: Third TCP connection, no HTTP bytes
    L-->>A: 503 and close third socket
    B->>L: GET on new connection
    L-->>B: 200
    A->>L: Finish upload on second socket
    L-->>A: 200
```

A single global limit of two would keep the bound and refuse B. Counting only active requests would let A keep opening idle connections. Both choices miss a requirement.

**Local policy.** [RFC 9112 §9.4](https://www.rfc-editor.org/rfc/rfc9112#section-9.4) leaves the number of simultaneous connections to deployments. Set `MaxConnectionsPerAddress` in [C#](../src/csharp/ServerOptions.cs) or `max_connections_per_address` in [Blood](../src/blood/README.md) and [Rattle](../src/rattle/README.md). Zero disables the limit. In Blood use the address-aware listener with a host peer lookup. Each hello example takes `PORT [LIMIT]`.

1. Count per listener, using the TCP peer alone. Ignore the port and HTTP fields. Fold IPv4-mapped IPv6 into the matching IPv4 key. Group other IPv6 addresses by the high 64 bits. Keep address families distinct.
2. When a listener accepts a socket with a known key, claim one place atomically if its current count is below the enabled limit. Never wait for an HTTP byte before deciding. For a socket over the limit, attempt one nonblocking [503](https://www.rfc-editor.org/rfc/rfc9110#section-15.6.4) with `Connection: close` and zero content length, then dispose of it. An unread request or a write failure can mean the peer sees a reset or only part of that reply. No handler runs.
3. Hold the place from admission through teardown, including the first head, all requests, time between requests and the final drain. Release once even on error. A request on the same socket needs no second place. No other key loses its allowance.

**Deployment boundary.** Choose a positive limit below the global slot count if other addresses need room. A shared proxy or NAT can make many users look like one peer. Leave the default off behind a proxy and enforce a client limit where the actual peer is visible. Separate listeners and overlapping generations have separate counts. Caller-supplied connections require admission at their host. A full listen queue, many distinct keys and unfair scheduling can still delay a new client. In C# and Blood a queued connection can trigger ordinary idle retirement before the listener knows its address. Rattle's extra accept worker checks the address before asking for an idle slot.

**Comparison.** nginx [registers its check in preaccess](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_limit_conn_module.c#L766-L772). It [counts by a configured key in a shared zone](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_limit_conn_module.c#L196-L290) and [defaults to 503](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_limit_conn_module.c#L564-L570). We match that status. Our earlier check includes connections waiting for their first header. nginx can share accounting across processes and configure keys by deployment.

### Which errors can a proof of the bound miss?

A listener that always says no never exceeds its limit. The first [model](https://github.com/davidfowl/wirelab/blob/7e08bbe/tla/AddressLimit.tla) required that B get in when A filled its own allowance. An independent replay found a server that still passed. It refused **every** connection from A. A reviewer changed the rule to check each refusal at the instant of the decision. At that instant the listener must already hold at least the limit for **that** key.

| Deliberate change | What detects it |
|---|---|
| Use the count observed before a competing accept | `Bound` sees three owners for A |
| Release before drain or forget to release on error | `Accounting` compares charges to live sockets |
| Use a global cap or refuse A unconditionally | `Eligible` requires a reason for every refusal. Both changes pass when that property is removed. |

[TLC](../tla/AddressLimit.tla) explored 1,215 distinct states for three A peers, one B peer, a cap of two and enough global slots. The unaltered model passed safety, deadlock and completion checks. Every peer attempts once. Weak fairness of the combined work action suffices because each action advances a peer toward a terminal state. This assumes even stalled peers eventually close. It establishes no time bound or fairness under continuous arrivals.

[Lean](../lean/AddressLimit.lean) checks that the counters agree with a list of live keys for arbitrary admission and release orders. Closing one restores room for its key. Changing one count preserves all other counts. Correct key selection, atomic check and increment, release exactly once and the actual socket lifetime are assumptions. Neither Lean nor the Rattle theorem stage verifies the whole listener.

### How to reproduce the address checks

Build the [examples](../examples) and the native Rattle targets as in [verify.sh](../verify.sh). From the repository root on Linux run

```sh
source env.sh
python -m tests.library.address_limit
python evidence/check-address-limit.py
python tests/server/simulation/listener.py --count 1000
(cd src/blood && blood test -k "address quota")
lean lean/AddressLimit.lean
python conformance/check.py --tlc ../scratch/tla2tools.jar
```

The [shared test](../tests/library/address_limit.py) uses two loopback sources and the sequence above, then closes one socket and checks that exactly one place returns. Six competing connections to an otherwise free address must yield two usable winners. Omitting the option and setting it to zero must both admit a third connection. The [C# schedule](../tests/server/simulation/ListenerSchedules.cs) separately checks refusal before any read, IPv4-mapped peers, the /64 boundary and the final drain. IPv6 grouping was exercised with synthetic addresses. The live clients used IPv4.

The [altered builds](../evidence/check-address-limit.py) admitted a third connection by moving the threshold by one in C# and Blood and bypassing refusal in native Rattle. The test requires an actual 200 for that third client to count a detection. All three changes were detected. The native Rattle run reused audited build actions and existing dependencies. The original and altered Rattle pair used [5a0a8b9](https://github.com/davidfowl/wirelab/commit/5a0a8b9). After merging [Early Hints](EARLY-HINTS.md), the updated Rattle example passed the address and consumer tests again. These SHA-256 values identify the tested builds.

| Artifact | SHA-256 |
|---|---|
| C# Example.dll | `251fe25bcb36aca11f36b8707c7a7dfd1b72a78ca077e8943aa48b1e5e5ced69` |
| C# Http11.dll | `87908c11440eb8e886c396aaa1e874564e4353f6ad1d47b09495f6565773c7ba` |
| Blood hello | `d83f2731197ee8588297b73dc2a6078b5bf49d813ed9240803dac07a33fb8ca9` |
| Rattle hello before Early Hints | `ae074a9a151d751a4e6453e748e2b910ab40741f2b50e94942bc459d8e25e17d` |
| Rattle hello without refusal | `ef6996452935398f037a383c8d28d1797518b653607d623351b3cc4401c3df41` |
| Rattle hello at [5e387cb](https://github.com/davidfowl/wirelab/commit/5e387cb) | `0c815c6afbe48a272ca0a897713fd75898f9e960bcc64edc5e57638b599f473e` |

## What do production servers bound by default?

A 1 MiB upload limit answers how much one request may send. It says little about how much memory 1,000 simultaneous uploads occupy. That depends on how many requests get in, whether the server reads ahead, where it buffers data and how quickly a stalled reader releases its slot.

These are HTTP/1.1 defaults in the pinned source. A distribution, proxy or application can change them. We read the sources and tests below. We did not benchmark the defaults or run the upstream tests for this comparison.

| Server | What stops more work from entering? | What limits a request already admitted? |
|---|---|---|
| nginx | [512 connections per worker](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/event/ngx_event.c#L13) when [unset](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/event/ngx_event.c#L1330). Upstream sockets also consume capacity. | [1 MiB body limit, 60 s body read timeout](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_core_module.c#L3933-L3939). The server can [arm the timer again](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request_body.c#L430-L446) as it waits for more input. A progressing upload may last longer than 60 s. |
| Apache httpd, event MPM | [MaxRequestWorkers](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/server/mpm/event/event.c#L4260-L4264) bounds active work. [Listener admission](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/server/mpm/event/event.c#L573-L595) also considers idle workers and connections. One idle keep-alive socket need not occupy a worker. | [100 fields, 8,190 bytes per field](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/include/httpd.h#L198-L204) and a [1 GiB default request body limit](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/server/core.c#L73). |
| Kestrel | [Ordinary and upgraded connection limits](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/KestrelServerLimits.cs#L208-L250) both default to null. A deployment must choose them. | [32 KiB of headers, 30,000,000 body bytes, 30 s for headers](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/KestrelServerLimits.cs#L23-L39) and a [240 byte/s minimum request rate with a 5 s grace period](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/KestrelServerLimits.cs#L364-L366). |
| Go net/http | [One goroutine per accepted connection](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3803). The host supplies any listener cap. | [1 MiB nominal header limit plus 4 KiB read allowance](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1019-L1045). [Read, write and idle timeouts](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3258-L3294) are off on a zero-value server. A handler can [limit the body](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L3607-L3621). |
| Node.js | [maxConnections](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/net.js#L2982-L2994) is optional. The [HTTP server pauses reads](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/internal/http/server.js#L1546-L1554) when replies back up. | [16 KiB header limit](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/src/node_options.h#L192), [60 s to receive headers and 300 s to receive a request](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/internal/http/server.js#L613-L638). Applications choose a body byte limit. |

Two tests illustrate why a counter alone is insufficient. [Kestrel](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/ConnectionLimitTests.cs#L24-L51) checks that closing a connection restores capacity. [Node](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/test/parallel/test-net-server-max-connections-close-makes-more-available.js#L27-L68) also exercises admission after close. Our [slot tests](../tests/library/idle_slots.py) check the new client's reply and continued use of other active connections.

Our default per-listener budget is 128 slots in [C#](../src/csharp/ServerOptions.cs). [Blood](../src/blood/listener.blood) and [Rattle](../src/rattle/src/lib.rs) admit 512 connections and serve eight at a time. Each listener defaults to 128 MiB of buffered request-body reservations. Eight 16 MiB reservations exhaust that budget even if C# has 120 slots left. Streaming bypasses that reservation. Socket buffers, application allocations, response queues and worker stacks still need their own measurements. A full listener can also stay within its memory budget while [every slot waits for a partial request](https://github.com/davidfowl/wirelab/issues/77).

### How should we compare servers with different compatibility requirements?

A default is a policy choice. Kestrel [matches nginx for header buffers and IIS for the body limit](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/KestrelServerLimits.cs#L18-L30). Its [per-request test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/MaxRequestBodySizeTests.cs#L158-L201) lowers an 8 GiB server limit to 4 GiB and expects 413 for one byte over. Go [explains why handlers may need different upload deadlines](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3258-L3274). Its [header timeout test](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L899-L925) expects the response to succeed beyond that deadline.

Consider a 16 MiB upload taking 40 seconds at a steady rate. A fixed 30 second body deadline rejects it, as ours did before [#101](https://github.com/davidfowl/wirelab/issues/101). [Now the body earns time](TEARDOWN.md#how-long-may-an-upload-take) and it is served. At 5 minutes it would still be refused. A service that promises to support an upload must allow enough time. A shorter deadline earns no performance credit for dropping required work.

Report defaults separately. For a comparison under load, give each server the same CPU and memory, require the same successful requests and match the admission, body and timing rules where possible. Record any differences, including buffering in a proxy. Count successful replies, refusals and timeouts separately. Measure peak memory, CPU per successful reply, tail latency for a concurrent small GET and time to recover capacity after the uploads end. A comparison that changes which requests must succeed answers a different question.

## What if the process may not open enough files?

Every connection is an open file to Linux, and `ulimit -n` says how many a process may have. **On Linux the C# server refuses to start if that is too few for its connections.** Before, it started, and later the whole process could end.

The .NET runtime opens files when it starts a thread. If its thread pool cannot start one because no descriptor is left, it throws an `OutOfMemoryException` on a thread of its own. No code of ours or yours can catch that, and .NET ends the process. With the default of 128 connections and a limit of 128 files, that took one client that opened connections until none was left. Most systems allow 1,024 or more, and there the default was never at risk. A `MaxConnections` above the limit was.

So [the listener counts first](../src/csharp/ServerOptions.cs): the files that are open, plus `MaxConnections`, plus 64 for the runtime and your handlers. If the limit is lower, listening throws an `InvalidOperationException` that has the numbers and says what to change. The example server had 33 open at that moment and grew by 4 beyond its connections while it served 128, so 64 leaves room.

It does not cover:

- Files, sockets and clients that your own code opens later, beyond those 64.
- Several listeners in one process. Each counts what is open when it starts, not what the others may still accept.
- `ServeConnectionAsync`, where the host accepts the connections.
- macOS and Windows. They have no `/proc`.

Blood and Rattle need no such check: at a limit of 128 files with 148 clients they went on, and served again when the clients had left. [descriptors.py](../tests/library/descriptors.py) checks all three. It fails on the C# server as it was, and on one that leaves no spare descriptors.

## What if idle clients hold every slot?

Keep-alive lets a client hold a connection it is not using. If such clients fill the listener, a new one has to wait for the header deadline, which is ten seconds by default. We measured 9.96 to 10.09 s with 64 slots in C# and Blood.

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) lets a server close an idle connection at any time. nginx uses that when it runs short. [`ngx_drain_connections`](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_connection.c) closes the connections that have been reusable longest, an eighth of them at once and at most 32. We read that code but did not run nginx's tests for it. In its pinned test suite we found only an HTTP/3 case, [`h3_reusable.t`](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/h3_reusable.t).

Our local policy requires **all** five conditions. [The C# read race](#can-a-client-be-busy-while-its-slot-looks-idle) exposed a gap in condition 3 that the [first-read change](#who-can-end-a-pending-read) addresses.

1. Every slot is taken.
2. Another client is in the accept queue.
3. The connection is waiting for a request and no byte of it has been read.
4. It has waited at least 100 ms.
5. Prefer the longest waits. Each scan can retire at most an eighth of the eligible peers, rounded down with a minimum of one when any qualify. C# retains at most 32 candidates and skips a peer if its stamp changed or its socket already reports queued input.

nginx starts before it is completely full. We wait until no slot is left, so a listener that is not full never closes a connection early.

| Every slot held by | New client waited before | Now |
|---|---|---|
| Clients idle after a reply | 10 s | about 0.1 s |
| Clients that never sent a byte | 10 s | about 0.1 s |

In Blood and Rattle a silent connection [needs no worker](#who-waits-for-a-quiet-connection), so this matters only at `connections` and `max_connections`. In Rattle the worker that accepts one client too many holds it. The thread that called `serve` closes the single connection that has waited longest, and the client takes its place. Only one client is held, so Rattle cannot close two for one. Each connection of a graceful listener needs a second descriptor so a stop can end a blocked read. A stop drops the held client unserved.

Before [#270](https://github.com/davidfowl/wirelab/issues/270) every Rattle connection held a thread, and one thread more than the limit looked for new clients.

In C#, [one task](../src/csharp/IdleSlots.cs) looks every 100 ms while the listener is full. In Blood, [the worker with the watch](../src/blood/room.blood) does the same and looks again 50 ms later. Blood picks the longest eligible wait first and checks for unread bytes. Each turn can retire an eighth of the eligible count rounded down, at least one when eligible and at most 64. Refill one place and confirm demand before retiring another. A departure invalidates an earlier observation even when another client has already filled that place. Under steady demand the 50 ms confirmation fits inside the next 100 ms cycle. [Vigil checks the refill order](vigil/refill_notice.vigil). Until December 2026 each Blood worker decided for its own connection, which took more care to avoid closing two for one client.

### How many requests may a connection carry?

**1,000 in C#, Blood and Rattle, like nginx.** The last reply says `Connection: close`. It was 100 until December 2026, a number we had never justified ([#350](https://github.com/davidfowl/wirelab/issues/350)).

- **Why not fewer:** each new connection costs CPU here, and a round trip to a client behind a network. Going from 100 to 1,000 [saved 4% to 16% of it](../bench/scale/README.md#what-did-the-higher-limit-change) per request.
- **Why not more:** C# gained nothing clear above 1,000. A limit means that every connection ends at some point. nginx raised its [default](https://nginx.org/en/docs/http/ngx_http_core_module.html#keepalive_requests) from 100 to 1,000 in 1.19.10. Go and Kestrel have no limit.
- **What stays at 100:** on a full listener with a client waiting, a connection that has had 100 requests [gives up its slot](#can-a-full-listener-warn-a-client-first) even if it has sent its next request early. So nobody waits longer than before. The [slot test](../tests/library/idle_slots.py) fills each listener with such clients.

`MaxRequests` in C# and `max_requests` in Blood and Rattle set a lower limit.

### Can a full listener warn a client first?

An idle close has a race. The client may already have sent its next request, and then it cannot tell whether the server acted on it. A reply has no such race. [RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) lets the server put `Connection: close` on it, and the client then knows not to send more.

All three listeners now do that first ([#264](https://github.com/davidfowl/wirelab/issues/264), [#268](https://github.com/davidfowl/wirelab/issues/268)). Just before a listener writes a reply, it gives up the connection if **all** of these hold.

1. Every slot is taken and another client is in the accept queue.
2. The connection has held its slot for at least 100 ms. C# used to compare whole milliseconds, so 99.1 ms could pass for 100. The [scripted listener](../tests/server/simulation/ListenerSchedules.cs) covers that.
3. No byte of a next request has arrived, in our buffer or in the socket. After 100 requests on the connection this no longer matters.
4. The request is complete and its reply has not started.
5. Nobody else is already making room. A reply can hold that claim for at most 100 ms, so a client that never reads its last reply cannot block the queue.

While replies keep making room, a silent peer keeps its slot for one second instead of 100 ms. If no reply made room in the last 100 ms, the shorter limit usually applies. In Blood and Rattle, if a reply made room during the oldest peer's current idle interval, protect it until 600 ms from the start of that interval. Further polls never restart this clock. Silent peers cannot hold a full listener either way.

| | Who looks for a waiting client | Who gives a reply the first chance |
|---|---|---|
| C# | The reply polls the listener, at most once per millisecond | The [watcher](../src/csharp/IdleSlots.cs) looks every 100 ms |
| Blood | The same | The [worker with the watch](../src/blood/room.blood) looks again 50 ms later |
| Rattle | The same, or a [worker already holds the client](../src/rattle/src/room.rs) | The caller waits until the new client has waited 50 ms and the idle peer 50 ms more than its 100 |

Without those 50 ms, Blood still closed a connection silently in 24 of 80 short runs, and Rattle lost 3 requests in one series. With them, 80 runs of each server had no silent close.

**Rattle used to give those 50 ms too early ([#478](https://github.com/davidfowl/wirelab/issues/478)).** They counted from the arrival of the client that waits. If a crowd fills the listener at once, they are over before any connection has had its 100 ms. A client that paused after its first reply could then be closed at 100 ms, although the busy ones made room with their next replies, at about 125 ms. The limit for a silent peer also fell back from one second to 100 ms at the first gap between such replies, which Blood had stopped doing in [#303](https://github.com/davidfowl/wirelab/issues/303). Eight slots, 16 clients, three seconds, 480 runs each, eight or 20 at a time:

| Rattle, built with rustc | Runs with a silent close |
|---|---:|
| Before | 134 |
| With the 50 ms after the peer's 100 | 6 |
| With the longer limit only | 140 |
| With both, as now | 0 |

No request was lost in any of them, because each client saw the end before it sent. The longest wait for a slot was about 0.4 s in all four. When everybody is silent, somebody still has to go without a word, now after 150 ms. [The scenario](vigil/quiet_owner.vigil) has both old rules, and [the check](../tests/server/admission/handover/check.py) starts a crowd whose first pause failed on the old rule every time.

**Rattle also served held clients out of order.** A worker that had just given up its slot could accept a newer client and take the slot back before the holder woke. Now a full listener holds one client and leaves the rest in the accept queue, so they are served in the order they arrived. A [unit test](../src/rattle/src/room.rs) sends four clients through one place and checks the order.

| 160 clients on 128 slots, 10 ms each way | Before | Now |
|---|---|---|
| Requests lost in four runs | 109 | 0 |
| Longest wait for a slot | 2.2 s | 1.0 s |

The [measurements](../tests/server/admission/handover/) include the costs. The median wait rose, because clients now take turns instead of a few waiting much longer than the rest. A busy client on a crowded listener also reconnects more often.

One arrival can now end more connections than one watcher batch in a rare case. If the selected connections take over 100 ms to leave, a finished reply may announce one more close in each further 100 ms. That peer loses its connection but no request.

A peer that has been silent for a second can still send as we close.

### What if the next GET arrives during selection?

This was Blood while each worker decided for its own connection. Now the worker with the watch closes, after a last look for unread bytes. Consider a full Blood listener with one worker. A waiter queues a GET. The worker finds no input on its own socket, scans the idle timestamps and polls the listening socket. During that work the first client sends just the `G` of a 37-byte GET.

| Event | Before #191 | After #191 |
|---|---|---|
| The worker selects itself for retirement | Closes immediately | Tries one nonblocking receive |
| The socket has the `G` ready | Client saw a reset | Reads `G`, keeps the original deadline, then reads the other 36 bytes and returns 200 |
| The final receive would block | No second receive | Can retire. A GET sent just after that sample still saw a reset. |

The local guarantee starts at a **positive read**. A client timestamp cannot prove that the worker read anything. Compare [nginx's pressure handler](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_connection.c#L1405-L1442), which sets the close flag and calls the read handler. Its [keep-alive path](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L3573-L3656) tests that flag before receiving more input. Blood spends one extra receive on a selected worker to preserve available input.

What does the waiter pay? The one-second admission check concerns silent peers. A peer that sends a prefix at each selection can keep working. In a [controlled run](../tests/server/admission/blood_recheck) the worker processed 99 more GETs and announced close on reply 100. The waiter finished after 15.53 seconds including the test pauses. The request quota bounds completed work on this connection. It gives no wall-clock guarantee. The [nginx keep-alive test](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/http_keepalive.t#L92-L97) also checks request counts. We reviewed the pinned sources and test without running nginx.

### When does an idle timeout become visible to the next caller?

The ten-second limit bounds when our listener accepts the next head. A proxy can still see a reusable connection after the worker's clock has expired. RFC 9112 §9.5 permits asynchronous close. For an ordinary POST, the cost of this gap can be a failed request because the intermediary cannot assume it is safe to retry.

Our [native Rattle listener](../src/rattle/src/room.rs) uses one absolute deadline for the first byte and the rest of the head, also when the connection moves between workers. The 100 ms receive cap decides how long a worker waits before it hands the connection back. The separate 100 ms threshold under pressure decides which connection may close.

| Arrival with a 300 ms head budget | Required behavior |
| --- | --- |
| A successor is already buffered | Inspect the buffer without polling the socket. |
| The first receive returns data at 150 ms | Continue with the remaining 150 ms. The receive cap alone cannot reject the data. |
| The receive returns EAGAIN at 110 ms | Wait without a worker for at most 190 ms. Recompute on interruption and before reading. |
| The bytes arrive in time and wait for a worker past 300 ms | Serve the request with a new head budget. The delay was ours. |
| The last read succeeds at exactly 300 ms | Expire the head without dispatching it. |

[Lean](../lean/IdlePoll.lean) checks the strict deadline for any finite list of wait durations. The [native traces and controls](../tests/library/IDLE-FIN.md#one-short-receive-before-poll) exercise actual calls. Neither guarantees a maximum delay between expiry and the client observing FIN. Keep upstream idle lifetimes shorter than the listener's and measure the margin under load.

### Who waits for a quiet connection?

A client that keeps its connection open and says nothing should cost memory, not a thread. nginx, Kestrel and Go all work that way. Blood and Rattle gave each connection a thread until [#270](https://github.com/davidfowl/wirelab/issues/270), so eight silent clients filled a default listener.

Now `workers` limits the requests served at once, 8 by default. `max_connections` in Rattle and `connections` in Blood limit the open connections, 512 by default.

**In Rattle** the workers share one epoll set.

1. A worker that finishes a reply waits up to 100 ms for the next request. If no other worker is free, it does not wait at all.
2. If nothing comes, the connection goes to [one epoll set](../src/rattle/src/room.rs). Its request count, its deadline, its place under the address limit and the timeouts of its socket go with it.
3. The first byte wakes one free worker, which takes the connection and reads.
4. The thread that called `serve` closes connections whose time is up. It needs no worker for that.

| Rule | What would break it |
|---|---|
| One owner at a time | A late event for a connection that has left. Each seat has a turn number, and an event with an old turn is dropped. |
| No request is lost | Reporting a connection before it is in its seat. Both happen under one lock. |
| A request that has arrived is never closed as idle | Closing on the clock alone. We look for unread bytes first. |
| Our delay is not the client's | Ending a request that arrived in time and waited for a worker. |
| A slow head gets its time once | Giving such a request its whole limit again. A client that sends a byte at a time then had 4 seconds where the limit was 2 ([#434](https://github.com/davidfowl/wirelab/issues/434)). It gets the time since a worker last had it, and at least 100 ms ([late_head.vigil](vigil/late_head.vigil)). |
| A pause of the process ends nothing | Taking an interrupted read for a lost client. Linux ends a read with a timeout when the process is stopped and goes on. Rattle then dropped an upload whose handler reads it. Now it reads again under the same deadline ([pause.vigil](vigil/pause.vigil)). |
| A remembered timeout is the real one | Keeping the old value after an upload or a 100 has set another. The worker would then stay with a quiet client for up to 30 seconds. |

A [TLA+ model](../tla/Room.tla) runs these steps in every order for three connections and two workers. Run `python tla/check-room.py`. It accepts the rules above and rejects four altered versions. It has no clock, and it does not show that the compiled code follows the steps. [Socket tests](../tests/library/quiet_connections.py) check the same rules on the real server: 320 connections on 8 workers, the request limit across workers, both sides of the deadline, uploads during a pause of the process, a full listener, and no further `setsockopt` for a socket that has its timeouts. [Ten altered builds](../evidence/check-quiet-connections.py) each fail one of them. Another fails the unit test for a head that arrives byte by byte. For the last rule a unit test asks the kernel for both timeouts whenever a connection starts to wait, and three more altered builds fail it. [timeouts.vigil](vigil/timeouts.vigil) states the rule. It is a model and is not judged against a build.

**In Blood** a poll set has one owner, so the workers cannot share it. They take turns at [the watch](../src/blood/room.blood).

1. The worker with the watch waits for bytes on every connection, accepts clients and closes what is out of time.
2. It serves the requests it finds, as an nginx worker does. Waking another thread costs more than a small request.
3. A handler may block. After a millisecond a watchdog passes the watch to a free worker, as Go does for a thread that is stuck in a call. If no worker is free, the watchdog keeps the watch itself.
4. When requests take over 50 µs on average, the worker passes the watch on before it serves, and shares the work.
5. After a reply of 32 KiB or more a worker stays with that client for up to 5 ms, if at least two others are free. It takes the connection out of the shared poll set and waits on one of its own. The worker with the watch puts it back later. Large replies then go out several at once instead of in turn. After small replies this costs more than it saves, so there the worker leaves at once.

| Rule | What would break it |
|---|---|
| No request is lost | The kernel reports new bytes once. A report for a connection that is with a worker must be kept until the worker returns it. |
| A worker empties the queue before it watches | Every other worker may be blocked. A request in the queue would then wait until some other client sends. |
| Requests that came first are served first | The watchdog may find requests that the last worker had not come to. If it leaves them there until a worker is idle, every later request overtakes them. In four hours of mixed traffic 49 of 480 half-minutes had a small GET that waited 2 seconds ([#433](https://github.com/davidfowl/wirelab/issues/433), [batch.vigil](vigil/batch.vigil)). |
| A stop and a deadline need no free worker | Leaving the watch for the next free worker when all of them are blocked. |
| A connection that a worker kept is watched again | Putting it back without asking what has come meanwhile. |

We found the second one with a [TLA+ model](../tla/Watch.tla) before any test did, and then wrote the test. The model has two connections and two workers, any handler may block for good, and it has no clock. Run `python tla/check-watch.py`. It rejects six altered versions. The [socket tests](../tests/library/quiet_connections.py) are the same as for Rattle, plus one for that rule. One for a batch that is left behind failed only in Blood, and Blood has six altered builds. [Another test](../tests/library/large_replies.py) covers clients that take large replies, and three altered builds fail it.

**In C#** the slots never held a thread while they waited. Their cost was the way back: .NET reads a socket event on one thread and continues the request on another. Since [#295](https://github.com/davidfowl/wirelab/issues/295) the listener has [its own watch](../src/csharp/SocketWatch.cs) on Linux, with the same idea as in Blood.

1. One thread waits on an epoll set for every connection in the process. It reads, calls the handler and writes the reply itself.
2. A second thread sleeps until a batch begins and looks again a millisecond later. If the first is still on the same batch, it takes the watch and gives the rest of the batch to the thread pool.
3. If the first thread was asleep, a handler blocked. The pool then serves everything for 10 ms, and for up to a second if that keeps happening. A thread that was only late, because it computes or lost its processor, changes nothing.
4. A batch goes to the pool after 200 µs, and from its second request on when requests cost more than 50 µs. Handing one over costs about 30.
5. At most one thread per processor is left behind in blocked handlers. After that the watch serves nothing itself until one returns.

| Rule | What would break it |
|---|---|
| No request is lost | The kernel reports new bytes once. A report for a connection that is still being served is kept, and looked at before the connection waits. |
| A blocked handler holds up nobody | Requests found together with it would stay in its batch. The second thread takes them. |
| A cancelled wait ends | A stop or a deadline ends a wait that no byte will ever end. If bytes came first, they win. |
| A client that has ended its side is noticed | Its end can be reported with its last bytes. Later reads then always ask the kernel. |

Run `dotnet Checks.dll watch` and `watch portable`, [the checks](../tests/library/csharp/WatchChecks.cs) for both ways to wait. [Eleven altered builds](../evidence/check-csharp-watch.py) each fail one of them. A [TLA+ model](../tla/SocketWatch.tla) covers three connections, any of whose handlers may block for good. `python tla/check-socket-watch.py` also rejects four altered versions. It has no clock and no cancellation.

**What it costs.** A handler that blocks delays the others by up to two milliseconds before the second thread steps in. An application whose handlers always block pays that about once a second, and is served by the thread pool the rest of the time, as before.

**In Blood** we first gave the watch to a thread of its own. Each request then crossed between threads twice. With 100 open connections that cost 22 µs of CPU per request, where a thread per connection had cost 17. The design above costs [about 7](../bench/scale/README.md).

### What if the request itself is slow?

A client can send half a request head and stop. Eight of those used to occupy all eight workers for ten seconds. Now the connection goes back to wait **with the bytes so far** ([#291](https://github.com/davidfowl/wirelab/issues/291)). When the rest arrives a worker starts the head over from its first byte. The parser never knows it was interrupted, so a request means the same however it was cut up.

- **One deadline.** It starts with the first byte and moves with the connection. More bytes do not extend it.
- **A fault is still refused at once.** A worker looks at every byte that arrives. It parses when a line ends, when a byte is not allowed, or when a line is over its limit.
- **Bytes that only lengthen a line are stored, not parsed.** One byte at a time would otherwise cost a parse for each. Every finished line does cost one, and [the limits on a head](SECTIONS.md) bound how many there can be.
- **It keeps memory, not a thread.** At most one head for each waiting connection, and the part of a body that has arrived.
- **A full listener does not close it to make room.** It has begun a request, so only the deadline ends it.
- **If every place holds an unfinished request, new clients stay in the kernel's queue.** Nobody can make room for them yet, and after a stop another process can still serve them. The [handover check](../evidence/check-listener-activation.py) lost such a client before this rule.

**In Blood** the watch keeps the bytes with the connection. A worker first looks for the empty line that ends a head. If it is missing, it parses a copy, and only when a line has ended or a byte is wrong. A head that arrives in one piece is parsed once. A request that ends while it waits is still [reported to the application](../src/blood/README.md).

A slow **body** works the same way when the server collects it for the handler. The connection keeps its head, the content so far and any unfinished chunk line. The next worker reads the head again, skips what was already decided and goes on.

- **What it reserved stays reserved.** That is its share of the [body budget](#how-much-body-data-may-a-listener-admit) and its place under an endpoint's limit. A chunked upload reserves the largest body allowed, so eight of those use up the default 128 MiB. The ninth gets a 503. Other requests go on.
- **`100 Continue` is sent once.**
- **A fast upload stays with its worker.** Each 64 KiB of content earns another wait of up to 100 ms, or 1 ms when no other worker is free. A trickle earns nothing.
- **A stop leaves it the grace period.** It was admitted before the stop. When the grace period ends, a worker cancels it and returns what it reserved.

Tests for [heads](../tests/library/slow_heads.py) and [bodies](../tests/library/slow_bodies.py) hold 160 unfinished requests on 8 workers and check that a new client is served. They cut requests at every position, send them byte by byte, repeat faults after a pause and check that capacity comes back. [Altered builds](../evidence/check-slow-requests.py) break fourteen of these rules in Rattle and fifteen in Blood, and each fails a test. A body that came in time is served even if every worker was busy past its deadline. For a stop, Rattle has a [unit test](../src/rattle/src/room.rs) and Blood the [outcome test](../tests/library/outcomes.py).

### What if the client reads slowly?

A finished reply that the client does not take also leaves its worker, in Blood and in Rattle ([#291](https://github.com/davidfowl/wirelab/issues/291)). The connection waits with the rest of the reply until the kernel has room to send more. It uses the same waits as a slow body.

- **One write deadline** covers the whole reply. Every wait spends it.
- **Requests sent behind it wait too.** They stay in the read buffer, which moves with the connection.
- **Waiting replies have a memory limit.** It equals the listener's body budget, 128 MiB by default. Past it the server ends the oldest waiting replies to make room, and [no more of them than needed](vigil/make_room.vigil). A reply counts before it waits, and only a waiting one can be ended. So the limit can be passed by one reply for each worker until the next one comes. A single reply larger than the limit keeps its worker.
- **A stop leaves it the grace period.** After that a worker cancels it.
- **It is not free in Blood.** Replies up to 64 KiB cost [4% to 8% more CPU](../bench/scale/README.md#where-are-we-behind) than before, about half a microsecond on a small one.

[Tests](../tests/library/slow_replies.py) stall 20 replies on 8 workers, read in small sips, disconnect halfway and go past the memory limit. The [outcome tests](../tests/library/outcomes.py) cover the deadline and both ends of a stop. [Altered builds](../evidence/check-slow-requests.py) break seven of these rules in Rattle and eight in Blood, and each fails a test.

### What if a handler makes its reply as it goes?

A handler in Blood or Rattle can write a reply in a callback, but that callback keeps its worker for as long as the client takes. There is now a second way ([#291](https://github.com/davidfowl/wirelab/issues/291)). The server asks the handler for the **next piece** once the client has taken the last one. Between two pieces the reply waits like any other, without a worker, and any worker may ask for the next one.

- **Only one piece is in memory** for each client, so a download of any size counts for one piece in the limit above.
- **The first piece comes before the head is sent.** If it fails, the client gets a 500. After that a failure closes the connection without the last chunk.
- **The declared length binds.** Too much, too little, or an empty piece with more to come ends the reply as a failure.
- **One write deadline** covers all pieces, as with every other reply.

[Tests](../tests/library/pieces.py) stop reading 20 downloads of 24 MiB on 4 workers and check that a new client gets its reply within a second. Then they read the rest and compare every byte. [Altered builds](../evidence/check-slow-requests.py) break seven of these rules in Rattle and eight in Blood. See how to use it in [Blood](../src/blood/README.md#making-a-reply-in-pieces) and [Rattle](../src/rattle/README.md#making-a-reply-in-pieces).

A [Vigil model](../vigil/models/pieces.vigil) states the rule. With one worker and two slow clients a newcomer waits 0 ms. If the handler writes the reply itself, the newcomer waits 1.5 s, until the slow client is done. The model must also fail when a handler is asked for every piece at once, or when each piece gets its own deadline. It is not checked against a build. The tests above are.

### Can a handler reply with a file?

Yes ([#417](https://github.com/davidfowl/wirelab/issues/417)). The handler names an open file, an offset and a length. That is `HttpResponse.File(handle, offset, length)` in C# and `Response::file(status, file, offset, length)` in Rattle. A Blood handler is pure and cannot open anything, so it sets `res.file` to a path and the server opens it. C17 has no such reply.

- **On Linux the kernel sends it** with [`sendfile`](https://man7.org/linux/man-pages/man2/sendfile.2.html). The bytes never enter the process. For a connection that the host accepted itself, or if the kernel refuses, the server copies blocks of 64 KiB.
- **The head goes out with the file.** C# and Rattle send it with `MSG_MORE`, so the kernel can put both in one packet and the client wakes up once. This cut CPU per reply by 7% to 20% for files of 1 to 64 KiB [on one machine](../bench/scale/README.md#what-does-one-packet-for-head-and-file-save) and changed nothing at 1 MiB. Blood's network layer, which tests can replace, has no such call. Blood reads a file of up to 8 KiB and sends it in the same write as the head, for 13% to 20% less CPU. A larger file follows the head in a second call.
- **The server closes the file once,** after the last byte, HEAD, a failure or a client that left. In C# that includes a handler that missed its deadline and returns a file nobody waits for. In Blood the compiler refuses code that forgets one. C# with `leaveOpen` and Rattle with an `Arc<File>` can share one file between replies, because each reply has its own place in it.
- **The length is checked before the head.** A file that is too short gives a 500, and so does a folder. If it shrinks later, the reply ends short and the connection closes. The gap is never filled.
- **A file can be of any size.** So can a stream with a stated length. In C# only content that sits in memory is limited to 2 GiB ([#430](https://github.com/davidfowl/wirelab/issues/430)).
- **One write deadline** covers the head and the file. A client that stops reading holds no worker, and its reply counts for a few bytes in the limit above.
- **We never turn a target into a file name.** That is the application's job, and so is refusing one that leaves its folder. In Blood a path with no file gives a 404 without the fields of the reply.

If the file changes while it is sent, the client can get old and new bytes in one reply, as with nginx. Replace files by renaming a new one over them.

[Tests](../tests/server/file_replies/checks.py) compare every byte for nine parts of an 8 MiB file, stop reading 40 replies, reset 30, cut the file during a reply and count open files after each case. A file of more than 4 GiB arrives whole while the server grows by less than 16 MiB. They run once with `sendfile` and once copying, and `strace` shows that the server reads none of the file in the first. [Altered builds](../evidence/check-file-replies.py) break these rules in all three languages, and the tests catch each one. A [Vigil scenario](vigil/file_reply.vigil) states who closes the file.

### What if a handler reads its upload as it arrives?

A streaming handler reads the upload itself and keeps its worker while the client is slow. It can now ask for the rest **in pieces** instead ([#356](https://github.com/davidfowl/wirelab/issues/356)). The server calls it with what has arrived. Between two calls the connection waits without a worker, like an upload that the server collects.

- **The handler gets content as it comes**, 64 KiB or a little more at most. Before the connection waits, the handler has seen every byte of content that came. The server keeps none of it.
- **Only the last call says that the upload is whole.** It comes after the last byte and any trailers. An upload that is cut, late or malformed never gets it.
- **The upload keeps its body deadline**, with the same credit for content, and its limit on decoded size.
- **A handler may answer early.** The connection then closes after the reply, as when a handler stops reading.

[Tests](../tests/library/received.py) run the checks for [slow bodies](#what-if-the-request-itself-is-slow) against such a handler: 160 unfinished uploads on 8 workers, every split of two requests, one byte at a time and faults after a pause. They also check that a part reaches the handler before the next one is sent. [Altered builds](../evidence/check-slow-requests.py) break these rules in both servers. See how to use it in [Blood](../src/blood/README.md#taking-an-upload-in-pieces) and [Rattle](../src/rattle/README.md#taking-an-upload-in-pieces).

**What still holds a worker?** A handler that reads or writes in its own loop, or waits for events. Eight of those still occupy all eight workers until a deadline passes. nginx, Kestrel and Go do not have this limit.

### Why did one waiter displace 30 peers?

One listen queue entry can make a socket readable for several polls. A poll tells us **someone is waiting**. It cannot count distinct arrivals. [#145](https://github.com/davidfowl/wirelab/issues/145) recorded 30 closures among 128 idle connections when only one client arrived. The test allows 16. We had no trace of those workers. We can reproduce the exact count on the [old watcher](https://github.com/davidfowl/wirelab/blob/ec0632c/src/csharp/IdleSlots.cs) by holding the selected reads across the next poll.

| Event with one waiting client | Old watcher | Current watcher |
|---|---|---|
| 128 idle, no free slots | Select 16 reads | Select 16 reads |
| Another 100 ms pass, all selected reads still pending | 112 eligible, select 14 more | Wait for the selected reads |
| Cancellation wins, workers still own slots | Up to 30 peers displaced | Up to 16 peers displaced |
| First worker publishes a vacancy | Client can enter | Client can enter |

**Local rule.** For one isolated arrival at capacity, charge every unresolved selection as a possible closure. The ceiling is one eighth of configured capacity rounded down, at least one and at most 32. An individual scan still uses the smaller eligible count. No new selection while a read decision or a retirement is pending. Delaying the worker can delay admission. The one-second test target remains unchanged.

* **A byte wins.** [The reader](../src/csharp/Wire.cs) clears the selection and finishes reading the request. If every selected read wins this way, the watcher must be able to try another idle peer.
* **Cancellation wins.** The reader ends input and leaves the selection visible through teardown. [Release](../src/csharp/IdleSlots.cs) publishes the vacancy before clearing the selection. Reversing the two writes opens an interval when the listener appears full with no retirement in progress.

The [scripted listener](../tests/server/simulation/ListenerSchedules.cs) runs the production selection, parsing and teardown code with substituted transport types. It delays completion of selected reads and then holds the drain separately. Removing either guard allows 30 retirements. Another schedule lets 13 reads return the first byte of a GET. With three connections closing, a second batch of 14 would still exceed the bound. The test requires all 13 requests to finish and the waiter to get its reply.

The [loopback trace](../tests/library/admission_timeline.py) gates workers just before release in a private build until the watcher finishes its second positive scan. It checks that all 16 selections belong to the first scan, no release precedes the second, and the same client gets a response. In [one run](../tests/server/admission/fixtures/idle-batch.json), the second scan finished 109.429 ms after the client started connecting. The worker that accepted it released its old slot at 109.591 ms. The complete response arrived at 111.246 ms. The [39 markers](../tests/server/admission/fixtures/idle-batch.log) run from the last empty poll through client receipt in log order. The observer sorts them by timestamp. A selection records a successful claim before cancellation. The uninstrumented [idle test](../tests/library/idle_slots.py) still checks the number of closed sockets.

```sh
source env.sh
python tests/server/simulation/listener.py --controls
python -m tests.library.admission_timeline --replay tests/server/admission/fixtures/idle-batch.json
python -m tests.library.admission_timeline --keep ../scratch/slot-traces
python -m tests.library.admission_timeline --replay ../scratch/slot-traces/*.json
python tla/check-idle-batch.py
lean lean/IdleBatch.lean
```

[Lean's `oneArrival`](../lean/IdleBatch.lean) proves the bound for every finite sequence of selections, returned bytes, cancellations and releases in the model, at any capacity. A scan can claim fewer than the maximum. The proof assumes a single watcher, a visible selection or vacancy through release and no new arrivals competing for it. The two weaker rules each admit a sequence with 30 confirmed cancellations. Lean does not prove that the compiled listener implements the model.

The [bounded model](../tla/README.md#how-many-idle-peers-can-one-arriving-client-displace) checks 128 initially idle peers, one waiter, two release steps and progress under weak fairness. The [release order control](../tests/server/simulation/listener.py) replays a watcher tick between the two writes in a temporary build. With 15 positive reads and one worker leaving, reversing the writes lets the watcher select another 14 peers. Neither the model nor a successful trace establishes a wall-clock bound. Multiple competing arrivals, unrelated disconnects and platform scheduling require separate evidence.

### How can we tell whether a connection closed too soon?

The [socket test](../tests/library/idle_slots.py) fills all but one slot with half-written requests. The last client sends another GET, reads the reply and falls silent. A new client queues immediately. We time from just before that GET to observing EOF, then check the queued reply and complete every half-written request.

That interval includes the GET itself and the delay before we see EOF. It gives an **upper bound** on how long the server waited. Seeing EOF after 11 ms rules out a 100 ms wait. Seeing it after 101 ms cannot prove a 100 ms wait. The C# check allows one millisecond for the resolution of its tick counter. The [altered builds](../evidence/check-idle-slots.py) reduce the interval to 10 ms in each server. Both must fail specifically for early retirement.

A separate check runs 40 follow-ups per client with a requested 30 ms pause. It reports the longest observed pause, including startup. On failure it gives the client, request number and time since the last reply and both sends. A scheduler can delay a client long enough for an ordinary idle close. We keep every failure visible. [The replay in #62](https://github.com/davidfowl/wirelab/issues/62) shows why a missing reply alone cannot tell us which side was late.

What this does not solve:

* **A client can send as we close.** The server may have decided to close before the request arrives. We aimed requests at that moment and lost 2 of 13,375 in C# and 0 of 551 in Blood. That was before they learned to [warn first](#can-a-full-listener-warn-a-client-first). The same race exists at any idle timeout. RFC 9112 §9.3.1 lets clients retry idempotent requests.
* **A client that has sent one byte keeps its slot** until the header deadline. Many of those can still fill the listener. In Rattle those cost no worker, so it takes as many as `max_connections`.
* **A client that always sends its next request early keeps its slot** for 100 requests. A request it sent ahead may then go unanswered. [RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) tells the client not to assume that we acted on it. Any other busy client [gives up its slot with a reply](#can-a-full-listener-warn-a-client-first).
* **Rattle's protocol fixture still waits for the deadline.** Only its public library closes idle connections.
* **A host that accepts its own connections** decides for itself.

### Were two Rattle connections served at once?

This section describes the listener before [#270](https://github.com/davidfowl/wirelab/issues/270), when each connection had its own thread. To repeat the instrumented runs, check out `0855ab3`.

A readiness snapshot cannot count simultaneous owners. In [#103](https://github.com/davidfowl/wirelab/issues/103) two writers stalled and two clients queued behind them. After releasing one writer, we found **both** queued sockets readable. That observation fits two different histories.

| What happened after one writer left? | First replacement | Second replacement |
|---|---|---|
| A ninth owner slipped in | Still owns a slot | Already admitted |
| The client read its first reply late | Reply still queued in the client kernel, server has retired its idle wait | Admitted after the first owner left |

The [timing probe](../tests/server/admission/rattle_timing.py) shares the [pressure setup](../conformance/run.py) with the ordinary suite. Six clients have each started the next GET. One stalled writer will drain, the other disconnects first. The ordinary run still requires exactly one readable replacement, reuses it and holds the slot with a partial request. In the delayed control we leave its reply unread and watch **only the other socket** for up to 800 ms. We require a complete first reply followed by EOF, a complete second reply and successful reuse of the second connection.

[Temporary instrumentation](../tests/server/admission/rattle_probe.py) records each worker's accept with the client's TCP port, entry after taking a slot, first successful read or buffered input, idle mark, successful retirement and exit before returning the slot. We join events by worker and port, then compare timestamps on the listener's monotonic clock. A retirement must consume the current idle mark with no intervening read and at least 100 ms elapsed. This is a local policy under [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5). An accepted connection can still be waiting for a slot.

The same distinction matters when a busy client sees EOF. On the uninstrumented native build at `dcbaf0c` under concurrent compilation, one run completed 328 exchanges. Another completed 321. Client 4 spent 131.799 ms between sending its previous request and reading the reply, then only 39.791 ms before sending again. It saw EOF on follow-up 34. The split schedule completed all 328 exchanges. Client timestamps alone cannot establish when the server began waiting or why it closed.

An independent replay by `root` at `676f45e` with the same public binaries also saw EOF, on client 2 at follow-up 7. With native builds paused, the replay still failed at 303 of 328 replies. Client 5 spent 136.954 ms between its previous send and reading the reply, then 32.379 ms before follow-up 16. That run passed the split schedule and both paused-writer schedules. The delayed replies were 147.475 ms apart.

Here is what the **server** saw on three private native runs built from the same revision. Times are milliseconds since each listener opened, rounded to three decimals. Client ports identify this run alone.

| Run | Old → waiting port | Last first-byte read | Idle mark | Waiter accepted | Retired | Owner left | Waiter entered | Idle elapsed |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Late reader | 50898 → 50908 | 50.484 | 50.514 | 200.393 | 200.441 | 202.496 | 202.544 | 149.928 |
| Two paused writers | 57920 → 57924 | 188.259 | 188.331 | 304.783 | 311.065 | 312.992 | 313.031 | 122.734 |
| Busy under load | 36342 → 36372 | 380.166 | 380.748 | 504.537 | 506.625 | 510.882 | 511.014 | 125.877 |

All eight expected ports still owned slots at the sampled retirement, and the selected peer had the oldest observed idle mark. Each replacement was accepted before retirement and entered after release. In the second run the client saw the two replies 131.435 ms apart. Delaying observation made consecutive owners look simultaneous.

The busy run **failed** at 296 of 328 replies. Client 5 attempted follow-up 9 just 38.925 ms after reading its preceding reply. The listener had observed only nine request starts including the initial GET. Its 125.877 ms wait satisfied the timer. The send itself took 32.510 ms. These separate clocks cannot tell us whether the next byte had already entered the kernel receive queue before retirement. In a separate split run the preceding write included the first byte of the next request. All 328 replies arrived.

We altered the temporary builds in two ways. A 10 ms idle setting retired the observed peer after **10.475 ms** and failed the 100 ms check. A nine-slot listener served a valid ninth reply while both writers were still paused. Its trace showed **nine concurrent owners**. A later busy run with the ordinary settings still failed at 297 of 328 replies, with a 128.604 ms idle interval and 37.447 ms between reading and sending. Detecting both altered builds leaves [busy-client progress](https://github.com/davidfowl/wirelab/issues/4) open.

A second checkout at `73bbbb8` replayed the same four native binaries. Reviewer `root` confirmed sequential admission with 165.263 ms between observations, rejected retirement at 14.112 ms and detected the ninth owner. The split schedule passed. Busy client 2 saw EOF on follow-up 8 after a 243.610 ms client pause and 191.716 ms of server idle time. The reviewer's remaining concern is a byte queued before retirement but unread by the worker. Such a case can still pass the timing check.

Build the native `:hello` and `:store` targets. Use fresh output directories. The first live command captures only wire observations. The second uses the checked Rattle build actions on disposable instrumented sources and two altered listeners. Both retain the 40 follow-ups and requested 30 ms pause. A busy-client miss fails the run and preserves the trace.

```sh
python -m unittest tests.server.admission.rattle_timing_test
python -m tests.server.admission.rattle_timing ../scratch/rattle-public --public \
  src/rattle/bazel-bin/hello src/rattle/bazel-bin/store
python -m tests.server.admission.rattle_timing ../scratch/rattle-timing
# Repeat the schedules with the same private binaries.
python -m tests.server.admission.rattle_timing ../scratch/rattle-repeat --replay \
  ../scratch/rattle-timing/{hello,store,early,extra}
```

These samples cover public listeners using their own sockets. The first-byte event records when the worker observed data, which may be later than kernel delivery. A successful read crossing a retirement is flagged for review. Slot entry and exit samples lie inside the actual ownership intervals, so they can miss a short overlap. Logging also changes scheduling. The traces cannot recover the exact ordering of a past uninstrumented failure or establish a bound on tail latency.

### Where did the second go?

The C# idle test fills 128 slots with clients that have finished a GET. It then gives a new client **less than one second** from starting its connection to reading the complete, correct response. This is our service target under [RFC 9112 §9.4](https://www.rfc-editor.org/rfc/rfc9112#section-9.4). One [run took 1.1 seconds](https://github.com/davidfowl/wirelab/issues/114). We had only the total time. We cannot recover where that run spent it.

Suppose two clients in separate runs both finish connecting at tick 1, the server accepts at tick 7 and the complete reply arrives at tick 9. At tick 5 was the slot still occupied?

| Event | Slot still held | Slot already free |
|---|---:|---:|
| Watcher sees a queued socket | 2 | 2 |
| Watcher selects the old peer for retirement | 3 | 3 |
| Old slot released | **6** | **4** |
| Replacement accepted | 7 | 7 |

[Lean](../lean/AdmissionTimeline.lean) proves that no rule using just the start, connect, accept and receipt timestamps and a budget can distinguish the two cases. The missing observation is **release of the slot that actually accepted the new peer**. In a batch of 16 retired sockets the first slot selected, the first slot released and the eventual owner can all differ.

The [private test build](../tests/server/admission/probe.py) records the watcher poll, successful retirement decision, release, accept and response call on Linux. The [observer](../tests/library/admission_timeline.py) joins the client's source port to the server's accept, checks that the same slot released the retired peer, then orders events by monotonic nanoseconds. A positive poll is when the watcher saw a queued socket. The kernel might have queued it earlier. In the third run below, the server observed it at 16.6 ms but the client returned from connect at 39.5 ms.

| Wait inserted | Queue observed | Retirement | Release | Accept | Server response returned | Client verified reply | Pending at 1 s |
|---|---:|---:|---:|---:|---:|---:|---|
| None | 32.6 | 204.3 | 228.8 | 230.4 | 234.5 | 242.1 | None |
| Before retirement | 0.4 | 1299.8 | 1311.5 | 1311.9 | 1315.2 | 1318.7 | Retirement |
| After release | 16.6 | 207.8 | 381.0 | 1630.8 | 1637.0 | 1654.0 | Accept |
| Before client read | 83.3 | 132.9 | 215.8 | 223.2 | 237.3 | 1259.5 | Client receipt |

Times are milliseconds from the start of connect in one Linux run. Each control adds 1,250 ms. Delaying the client alone missed the target despite a completed server write. A client can also receive a reply before the server logs the write continuation. Lean therefore uses the start of response handling as the last required server marker. `agreement` relates the first pending event to elapsed intervals for every ordered trace. A release at the deadline counts as completed. A final receipt at the deadline misses the strict target.

Run from the repository root with .NET 11 and Lean installed. Choose a new output directory.

```sh
source env.sh
python -m unittest tests.library.test_admission_timeline
python -m tests.library.admission_timeline --keep ../scratch/admission
python -m tests.library.admission_timeline --replay ../scratch/admission/*.json
```

The test stops on a real miss and retains the first trace. Replay checks the JSON against the sibling server log and instantiates the theorem on the integer timestamps. A successful replay certifies the interval calculation even when the target was missed. The clock source, placement of the probes, single queued client and socket identities are assumptions. Instrumentation changes scheduling. The ordinary [idle test](../tests/library/idle_slots.py) also records client timings on a miss and leaves the server unchanged. The busy-client schedule needs a different trace.

### Can a client be busy while its slot looks idle?

Yes. A client measures its pause from **verifying the last reply**. C# starts the idle clock when it **waits for the next read**. In run B, 270 ms passed between those two events. Even a 30 ms pause put the next send after the server shut down reads.

The [observer](../tests/library/busy_timeline.py) keeps the earliest worker failure by monotonic timestamp. It joins the client's local TCP port to one accepted socket and follows that socket within its slot. These are the first two instrumented 128-client failures in [#115](https://github.com/davidfowl/wirelab/issues/115). Times in ms are relative to the idle mark. Negative times precede it.

| Observation | A · slot 33, port 36992 | B · slot 39, port 34558 |
|---|---:|---:|
| Client and failed follow-up | 32 / 23 | 38 / 10 |
| Previous send started | −7.657 | −9.643 |
| Server read returned bytes | −0.032 | −1.752 |
| Server response call returned | −0.004 | −0.010 |
| Idle clock sampled | 0 | 0 |
| Client verified previous reply | 16.054 | 270.111 |
| Next send started | **51.390** | **300.155** |
| Next send returned | unrecorded | 300.241 |
| Watcher saw full listener and queued peer before scan | 110.267 | 246.650 |
| Age at scan in whole clock ticks | 110 | 295 |
| Successful compare-and-exchange logged | 114.894 | 297.593 |
| Receive shutdown returned | 115.119 | 297.945 |
| Server read returned zero | 115.883 | 298.025 |
| Send shutdown returned | 118.295 | 303.742 |
| Client observed EOF | 118.365 | 303.877 |
| Slot released | 118.465 | 304.043 |
| Waiting peer accepted | 118.879 | 304.180 |

In A, starting a send tells us nothing about when the kernel accepted the data. In B, the zero-byte read preceded even the attempt. Both scans met our age threshold. Both clients failed their schedule. Logging changes scheduling. We cannot attribute the original uninstrumented EOF to either history.

**What if the entire exchange takes less than 100 ms?** The original observation was 56.88 ms from starting the preceding send to seeing EOF. [Lean](../lean/BusyTimeline.lean) proves that a difference of 100 whole milliseconds requires at least 99 ms plus one nanosecond. If an eligible retirement caused that EOF, the selected wait began **before** the preceding send. The same client observations also permit a close for another reason in the event model.

Three one-slot schedules in the [original private .NET build](https://github.com/davidfowl/wirelab/blob/d50a583/tests/server/admission/busy_probe.py) separated the possibilities.

| Schedule | Where the worker is when the watcher checks the stamp | Result |
|---|---|---|
| Stale selection | Already waiting again after serving another GET | Stamp changed. Retirement failed. A third GET succeeded. |
| Read races retirement | Read returned bytes, worker paused before clearing the mark | Old stamp still matched. Receive shutdown succeeded. The buffered GET got a reply and the next attempt saw EOF. |
| Late sender | Still waiting for bytes | Watcher retired the peer. Client sent after send shutdown and saw EOF. |

The middle case violated our first-byte policy. RFC 9112 §9.5 sets no 100 ms minimum. Lean checks the arithmetic and the changed-stamp rule. The mapping from log entries to socket operations and the shared Linux monotonic clock remain assumptions.

### Who can end a pending read?

Send just the `G` of a GET while the watcher is choosing an idle connection. Let the read complete. Pause the worker before it clears the idle stamp. On the [old listener](https://github.com/davidfowl/wirelab/blob/d50a583/src/csharp/IdleSlots.cs), the watcher could shut down receive at this point. The worker parsed `G`, read EOF and sent **400 before the client sent the suffix**. A test sending the entire GET in one write missed this failure.

[The watcher](../src/csharp/IdleSlots.cs) now cancels the outstanding first read. [The worker](../src/csharp/Wire.cs) checks the [receive queue once more](#what-if-input-arrives-during-idle-cancellation) if that read reports idle cancellation. A positive result keeps the original connection token and head deadline for the remaining bytes. The request can finish even if the watcher selected its old stamp.

```mermaid
sequenceDiagram
    participant C as Client
    participant R as Reader
    participant W as Watcher
    C->>R: G
    Note over R: Read returned one byte
    W->>R: Cancel selected wait
    Note over R: Detach old token
    C->>R: ET / HTTP/1.1 and remaining fields
    R-->>C: 200
    C->>R: GET on the same connection
    R-->>C: 200
```

The atomic stamp exchange also assigns responsibility for disposing the cancellation source. If the watcher claims the stamp first, it owns that source. The worker detaches it before publishing another wait. If the worker resumes first, the old selection fails. The **defer** control suspends the watcher after the exchange until the worker starts a new wait. Cancelling the old source must leave the new read usable.

The [allocation check](../tests/server/admission/cost/Program.cs) measured 208 bytes on average for the first wait per connection and zero bytes in 10,000 warmed, uncontested wait/resume pairs on .NET SDK 11.0.101. This measures slot bookkeeping on one thread. It excludes socket I/O, the lifetime source and the cost of handling a cancellation. A separate check holds a cancellation callback open during slot reuse.

```sh
source env.sh
dotnet run --project tests/server/admission/cost -c Release
python -m unittest tests.library.test_busy_timeline tests.library.test_admission_timeline
python -m tests.library.busy_timeline --controls-only --keep ../scratch/orders
python -m tests.library.busy_timeline --keep ../scratch/busy
python -m tests.library.busy_timeline --replay ../scratch/busy
```

Use new capture directories. The five controlled orders cover stale selection, a complete read, a late send, a split GET and deferred cancellation. The full command adds 128 clients attempting 40 follow-ups each. Replay uses saved client JSON and server logs. The full run and its replay both exit nonzero on a busy failure even if Lean verifies the timestamps.

[Run the Blood admission checks](../tests/server/admission/handover/window/#test-a-new-blood-build)
on a single native example. Excess idle closures and late first replies
fail independently. The [split workload](#what-waits-when-the-listener-is-full)
reports both time waiting for capacity and the cost of using it.

[The busy-client target remains open](https://github.com/davidfowl/wirelab/issues/4). In one run the client waited 266 ms after the last reply and started sending after the server closed. Protecting a completed read cannot guarantee a reply to a future send. The [admission observer](../tests/library/admission_timeline.py) also saw the same queued client on two polls before accept. It times from the first observation and still requires a unique release and accept on the replacement slot.

### Does the server keep working when all 128 clients pause?

A sleeping client can leave the server in two different states. After a complete GET the worker can wait idle. Give it the first byte of the next GET and it has a partial request to finish. [#120](https://github.com/davidfowl/wirelab/issues/120) compares both schedules using the same byte stream. Each client checks one initial reply and 40 follow-ups. An extra client queues after 200 ms. Every worker requests a 30 ms sleep after each follow-up, including the last.

| Write | Ordinary | Active |
|---|---|---|
| Initial | `GET / …` | `GET / …G` |
| Follow-ups 1 through 39 | `GET / …` | `ET / …G` |
| Follow-up 40 | `GET / …` | `ET / …` |

Here `…` includes the rest of the request through its final CRLF. The extra G comes **after** the empty line. [Lean](../lean/BusyProgress.lean) proves equality of the concatenated bytes for any nonempty message and any follow-up count. It also proves that every nonfinal active write leaves exactly one byte of the next message in the written prefix. Duplicating the G in the last write broke the first proof while the second still held. A [separate test](../tests/library/test_busy_progress.py) checks the actual Python client's writes. Neither proof says when TCP delivers them.

**Observed progress.** Three Linux runs on the same host, .NET SDK 11.0.101, four CPUs of quota. Each cell shows verified replies / misses / requests never attempted after a miss. The extra client is separate. Each column launches a fresh server. The first run used an earlier counter reader without thread-pool samples.

| Run | Ordinary DLL | Active DLL | Ordinary with event log | Active with event log |
|---|---:|---:|---:|---:|
| First | 4,831 / 16 / 401 | 5,248 / 0 / 0 | 5,228 / 1 / 19 | 5,248 / 0 / 0 |
| Second | 5,219 / 1 / 28 | 5,248 / 0 / 0 | 5,248 / 0 / 0 | 5,248 / 0 / 0 |
| Third | 5,228 / 1 / 19 | 5,248 / 0 / 0 | 4,947 / 12 / 289 | 5,248 / 0 / 0 |

The first traced failure began after send shutdown. In the third traced run, nine local sends returned before the whole millisecond of the scan began. The preceding listener poll places two more before the scan. One returned later but before the watcher logged its candidate. In all twelve cases the worker observed a cancelled read. [#121](https://github.com/davidfowl/wirelab/issues/121) tests a socket with a byte already waiting. The earlier trace did not record this fact. **The cause of each ordinary DLL miss remains unknown.** A trace from a separate process cannot supply its missing events.

**What did the pause cost?** The third run used the [ordinary example](../examples/csharp) with a [startup hook](../tests/server/admission/metrics/StartupHook.cs). No HTTP method was instrumented. The hook samples the .NET global work queue with at most one outstanding callback, spaced at least 25 ms apart. Its latency includes dispatch and scheduling. It does not identify the worker that handled any GET.

| Third run, ordinary DLL | Ordinary writes | Active writes |
|---|---:|---:|
| Server CPU time | 3.016 s | 2.326 s |
| Managed bytes allocated | 6,293,968 | 7,385,584 |
| Peak resident memory since launch | 45.04 MiB | 46.52 MiB |
| Completed work queue samples | 105 | 82 |
| Longest callback delay | 38.09 ms | 62.80 ms |
| Client p99 sleep beyond requested 30 ms | 68.76 ms | 32.92 ms |
| Client pauses of at least 100 ms before another write | 45 | 4 |
| p99 follow-up write start to verified reply | 78.86 ms | 39.15 ms |
| Additional client, connect start to verified reply | 606.59 ms | 1,104.15 ms |

The counters include observer and runtime costs. Linux named every managed thread `dotnet` here, so worker-only kernel scheduling delay is unavailable. Client sleep times include the delay in resuming Python. Follow-up latency starts at the suffix write for active clients. These single runs have different numbers of completed requests and variable CPU availability. They cannot rank performance.

**Who waited?** In the third private active run the extra client spent 1,209 ms from the first positive listener poll to accept and 0.50 ms from accept to verified reply. A positive poll bounds the start of queueing. The client had no claim on an active slot. The separate idle admission test still requires a response within one second when there are idle slots. Protecting all active clients can make the waiting client wait longer.

Run on Linux from a new output directory. The [driver](../tests/library/busy_progress.py) retains client timestamps and every miss. It rejects a private listener with a 10 ms interval using the same 100-tick rule. In the three runs the altered listener selected a peer at 16, 17 and 20 ticks.

```sh
source env.sh
dotnet build examples/csharp -c Release
lean lean/BusyProgress.lean
python -m unittest tests.library.test_busy_progress
python -m tests.library.busy_progress --keep ../scratch/progress
python -m tests.library.busy_progress --replay ../scratch/progress
python -m tests.library.busy_progress --replay ../scratch/progress --active-only
```

The full capture and replay exit nonzero on any loss. The last command checks only the two active schedules and the early timer control. A pass there leaves the full verdict unchanged.

### Why can a 30 ms pause end in EOF?

A worker can start waiting for the next request while its last reply is still unread. In [one controlled connection](../tests/server/admission/busy_gap), the worker selected the idle connection after 107 ticks. The client then verified a complete 200, paused for 30.146 ms and sent another GET. It saw EOF. With no queued client, both GETs completed even after a longer delay.

If selection was recorded before the next send, [Lean](../lean/BusyGap.lean) proves that at least `max(0, 99,000,001 ns − client pause)` of the mark-to-candidate interval had elapsed by verification. The candidate marker precedes the atomic claim. To attribute the failure, check the successful claim and the uninterrupted final wait on that same socket. A client-side timer alone cannot establish either.

[Two full runs](../tests/server/admission/busy_gap#did-the-full-listener-make-progress) recorded six EOFs across 32 launches. The three traced follow-ups started after retirement. The three ordinary failures remain unexplained. Keep the original busy-client target and the separate idle admission limit.

### What if a byte is waiting in the socket?

A local send can finish before the watcher scans. That still leaves three different server states.

| Server observation | C# listener action |
|---|---|
| No input reported, idle read outstanding | Try to claim the same idle stamp and cancel that read. |
| Socket reports a byte, worker has yet to receive it | Skip this peer and try the next oldest eligible candidate. |
| Read already returned a byte, worker has yet to clear the stamp | Preserve that result even if the watcher claimed the stamp. |

The [watcher](../src/csharp/IdleSlots.cs) asks `Socket.Available` only for selected candidates under pressure. The check consumes no bytes. A zero is a snapshot. Input may arrive immediately afterwards or already be in a completing read. That is why the [earlier cancellation rule](#who-can-end-a-pending-read) still matters. Skipping a peer leaves the retirement budget intact. If all 32 probes fail, the watcher can continue [past the last attempted peer](#can-32-readable-peers-hide-a-silent-one) at the next poll.

In the [scripted listener](SIMULATION.md) a read is already pending. At 99 ms we queue `G` without completing that read. At 100 ms the old listener retired the peer. The changed listener leaves it open. With a second idle slot the waiting client gets that slot at the same poll. With one slot it waits until the reader has received the suffix, served the GET and spent another 100 ticks idle.

The [Linux loopback check](../tests/server/admission/ready.py) uses a different ordering. A private build pauses the reader after it publishes its idle stamp but **before** it issues the next receive. A client sends `G` and a second client queues. Only a positive byte count releases the reader on the passing path. After the worker receives that byte, the client sends the suffix. In three runs, both clients got complete replies. The watcher reclaimed the first slot after 195, 196 and 192 fresh ticks.

```sh
source env.sh
python -m tests.server.admission.ready
python tests/server/simulation/listener.py --controls
```

**Cost and limits.** The measured ordinary example ran the same 128 × 40 follow-ups used above. The active schedule completed all 5,248 incumbent replies. The original writes completed 5,221 with one miss and 26 subsequent requests never attempted. The server used 1.606 and 2.691 CPU seconds respectively, allocating 7,434,720 and 6,283,184 managed bytes. The extra clients waited 1,044.56 and 429.59 ms for complete replies. These are single runs of different workloads. The slot bookkeeping check still measured 208 bytes per first wait and zero over 10,000 warmed uncontested waits.

A separate private run lost nine replies with the original writes. Six attempts began after send shutdown and two more after the retirement decision. One order was unresolved. No positive availability check was logged during that run. The controlled case establishes a specific fix. The original busy-client verdict remains a failure.

### What if input arrives during idle cancellation?

A watcher selects an idle connection. Its read is cancelled. Before the worker handles cancellation, the client sends the first byte of its next request. At [8250733](https://github.com/davidfowl/wirelab/blob/8250733/src/csharp/Wire.cs) the worker shut down receive without looking again. RFC 9112 §9.5 permits an idle close. Preserving bytes already waiting at this later point is a local C# policy.

| Observation after the cancelled receive finishes | Worker obligation |
|---|---|
| Header timeout or server cancellation | Honor the original cancellation. |
| No queued input | End receive and retain the selection until release. |
| Input available | Issue one receive with the original header token. Keep the slot selected while the read is pending. |
| Receive returns a positive count | Resume the slot and parse those bytes exactly once. Keep the original deadline for any suffix. |
| Receive returns zero or fails | End input or unwind. Keep the slot selected until release. |

Only the worker can perform this second check. The previous receive must have completed without consuming bytes. The watcher still probes at most 32 sockets per poll. A cancelled worker can separately sample its own socket once. A successful request can leave the waiter queued until another idle interval. There is no grace timer.

```mermaid
sequenceDiagram
    participant C as Client
    participant R as Reader
    participant W as Watcher
    W->>R: Cancel the selected idle read
    R->>R: Receive reports cancellation
    alt Byte already queued at final sample
        C->>R: G
        R->>R: Read G under the original deadline
        C->>R: ET /next HTTP/1.1 and fields
        R-->>C: 200
    else Queue empty at final sample
        R->>R: Commit to ending input
        C->>R: GET may arrive here
        R-->>C: EOF
    end
```

The [TCP schedules and proofs](../tests/server/admission/recheck) distinguish these orders. A client send completion cannot tell them apart. Even a complete GET can still [arrive after the last empty sample](../tests/server/admission/cancel_window). A peer that has started a request can use the remaining header deadline. This rule supplies no wall-clock guarantee for a waiter.

### Can 32 readable peers hide a silent one?

Yes, in [8ef1c4a](https://github.com/davidfowl/wirelab/blob/8ef1c4a/src/csharp/IdleSlots.cs). Fill the listener with 33 connections. Hold the first 32 readers with a byte already queued on each socket. The last connection sends nothing. Now a new client connects. The first poll correctly skips 32 readable peers. The next poll sorts the same slots and skips exactly the same peers again. The silent peer can remain out of reach as long as those completions are delayed.

The [watcher](../src/csharp/IdleSlots.cs) now remembers where a failed scan stopped. It orders eligible slots by idle stamp and then by slot index. The second key matters when many workers started waiting in the same millisecond.

| Poll with a waiting client | Possible socket checks | Action |
| --- | --- | --- |
| 1 | Slots 1–32, all readable | Save the last key and the original age cutoff. Cancel nothing. |
| 2 | Slot 33, silent | Check the same stamp again and claim the read. Forget the cursor. |
| Next poll, if retirement is still pending | None | Wait for the read outcome or release under the [existing rule](#why-did-one-waiter-displace-30-peers). |

Every poll still inspects the slot stamps, including earlier slots, before trying any socket. A continuation only considers keys after the saved key and waits that already met the 100-tick floor at the original scan. No socket or cancellation token is saved in the cursor. A successful claim, a pending retirement, exhaustion, an observed empty queue or a new watcher clears it. The cancellation budget uses the number of **remaining** eligible peers. If 32 readable slots precede eight silent ones, the second poll can claim one of those eight. Charging all 40 again would allow five.

[Lean](../lean/IdleSweep.lean) proves that with stable ordered outcomes, a persistent waiter, a full listener, no outstanding retirement and at least one successful candidate, a fresh sweep makes its first selection in at most `ceil(n / 32)` polls for `n` eligible slots. Repeating the first page can miss the 33rd slot for any number of polls. `cursorSuffix` proves that comparing both parts of the last key retains exactly the unvisited suffix of a strictly ordered snapshot. `cursorDrop` connects that result to the list of possible outcomes. Ignoring slot indices on equal stamps breaks the suffix proof even though the abstract page-count proof still passes. We still assume the C# scan constructs the specified order and the same peer outcomes remain available. This is a bound on polls that run. It gives no wall-clock deadline, no guarantee that cancellation wins and no bound under arbitrary churn.

The [scripted listener](../tests/server/simulation/ListenerSchedules.cs) checks tied and distinct stamps, the 32-probe limit, new waits during a scan, the remaining budget, and HTTP replies to delayed readers and the waiting client. The [TCP component check](../tests/server/admission/idle_sweep) tests the real socket observations. The [ordinary workloads](../tests/server/admission/idle_sweep#what-happened-under-load) still lose replies. Nothing in this example establishes that the old scan caused those losses.

## What if the client stops reading?

A server can satisfy the idle-client test and still block every other client during a write. Consider a listener with two free slots. A pipelines a large GET followed by a small one. B needs a short response. A deliberately waits for B before taking more data.

```mermaid
sequenceDiagram
    participant A as Slow reader
    participant S as Listener
    participant B as Fast reader
    participant C as Waiting reader
    A->>S: Pipeline large and small GETs
    S-->>A: First head and body prefix
    Note over A,S: A pauses. Its send queue fills.
    B->>S: GET /small
    S-->>B: Complete reply
    C->>S: GET /small
    Note over S,C: Both slots busy. C waits.
    alt Resume
        A->>S: Read again
        S-->>A: Remaining bytes and ordered replies
    else Disconnect
        A--xS: Close with unread data
    end
    S-->>C: Complete reply
    B->>S: GET /small on B again
    S-->>B: Complete reply
```

**Ordering is per connection.** [RFC 9112 §9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2) requires ordered responses to pipelined requests. It places no ordering between A and B. Our local policy adds three requirements.

1. B can finish with a spare slot while A cannot write another byte. Never hold a store lock across a client write.
2. On A's connection, a successor cannot get ahead of unsent content. Receiving the last byte in the client application is a separate event. A server can submit the next response once the transport preserves that order.
3. After completion or failure, release A's slot. C can then finish while B remains connected and reusable.

[Lean](../lean/Pressure.lean) isolates the interval before B gets its first response. Suppose A can enqueue at most one more unit before filling its window and B needs two steps. Each unit queued for A consumes one opportunity to defer B. After at most three work steps B must finish. The general bound is the unused part of the smaller of the window and output size, plus B's remaining work. It assumes an independent slot, work whenever enabled, finite service and no retries. The [adapter](../conformance/PressureAdapter.lean) must show B can run when A cannot advance. An implementation that only serves B once A's whole response fits fails this obligation for any smaller window. This argument gives no wall-clock guarantee.

[Pressure.tla](../tla/Pressure.tla) continues through resumption, abort, release and B's reuse. The finite model tracks four remaining units with a one-unit window. Weak fairness applies to the disjunction of work actions. A waits for B by construction. No fairness assumption rescues a serialized dispatcher. The normal run explores 28 states.

| Change | Expected observation | How to check |
| --- | --- | --- |
| Wait for all of A's output before serving B | Deadlock with one unit queued and none taken | Withhold reads until B receives its reply |
| Forget to release after disconnect | C cannot run while B stays connected | Occupy all other slots and queue C before closing A |
| Send the marker after a prefix | Ordered boundary fails | Resume and check every octet and the exact next response |
| Admit C while both slots are occupied | Capacity fails | Check silence while A and B remain live |
| Omit the capacity invariant | The overbooking model passes in 58 states | Removing a requirement can hide the error even when progress holds |

The [portable test](../conformance#output-pressure-adapter) holds all other slots open and reuses them after C finishes. It passed at 128 slots for .NET 11 and eight each for Blood and native Rattle. The [seven-server experiment](../bench/PRESSURE.md) separately measured sender queues, CPU, memory and latency at lower occupancy. Neither observation proves fairness under sustained arrivals or after an arbitrary number of cancellations.

## When can a listener reuse a slot?

A client can disconnect while its server worker still owns a socket, buffers and a pending write. Counting the disconnect as a free slot can admit a replacement before the old worker finishes cleanup. Counting only successful writes can strand the slot forever. RFC 9112 leaves worker ownership to the implementation. Our policy requires cleanup before release and independent progress as each slot becomes available.

Take a full listener with three owners. A and B are paused writers. C stays open. D and E are waiting. No particular order between D and E is required.

| Event | Who still owns a slot? | Observable check |
| --- | --- | --- |
| C gets a response | A, B, C | Both waiters stay quiet |
| A disconnects | A until cleanup, B, C | No wire event proves cleanup |
| A finishes cleanup and releases | B, C and then one waiter, say E | C and E answer again while D waits |
| B disconnects, cleans up and releases | C, E and then D | All three answer again before any closes |

[Lean](../lean/Pressure.lean) proves that for any finite prefix of this recovery model, **free slots at the end + admissions = free slots at the start + releases**. It separately counts closed slots awaiting release. With zero free slots and zero releases even a hundred disconnects cannot admit anyone. The refill theorem constructs a schedule preserving the positions of active and paused owners. It assumes cleanup can succeed and waiters are available. It does not force a runtime to execute the schedule.

[TLC](../tla/Recovery.tla) checks limits 3, 8 and 128 with all but three owners held fixed. Weak fairness applies separately to driver disconnects and to enabled server work as a group. With two disconnects and finite monotone work, the check reached 120 distinct states in 153 generated states at depth 16. Waiting for both disconnects before admitting either waiter violates independent admission. Overbooking violates the bound. Missing release deadlocks. Allowing release before cleanup violates `Held`. **Delete just that invariant and the same early release passes all remaining checks in 294 distinct states.**

Run `python conformance/check.py --lean --tlc ../scratch/tla2tools.jar`. The [portable observer](../conformance#output-pressure-adapter) replays both disconnect orders and adds cases where a writer drains normally. It checks exact bytes, silence and continued service. Here is where the ordinary listener returns its capacity. These are source-level correspondences. We have no refinement proof for the code or operating system.

| Listener | What ends before the next accept? |
| --- | --- |
| [C#](../src/csharp/Server.cs) | Each `ConnectionSlot` iteration scopes the accepted socket with `using`. Disposal follows successful drain or the error path as the iteration exits. |
| [Blood](../src/blood/listener.blood) | Each `accept_loop` calls `serve`, attempts `finish_output` and consumes the descriptor with `close` before looping. |
| [Rattle](../src/rattle/src/phase.rs) | The worker passes the socket by value to the [server](../src/rattle/src/lib.rs). The session's buffered reader owns it through the output shutdown attempt and drops before the handler returns to the worker. |

This correspondence concerns the end of a connection owner's work. It gives no bound on kernel retention, unrelated application tasks or bytes kept in a store.

## How much body data may a listener admit?

A connection slot and a body reservation answer different questions. With 128 slots and a 16 MiB per-request limit, the old C# listener could accept **2 GiB** of request content. The default shared budget is now **128 MiB per public listener** in all three libraries. It can be set lower or higher, independently of slot count, but must accommodate at least one maximum-size request.

An optional [endpoint plan](../docs/ARCHITECTURE.md#endpoint-plans-and-shared-admission) tightens the individual decoded limit to the lesser of the listener and endpoint limits. This is also the chunked reservation for a buffered endpoint. Never charge the listener maximum and refund the difference during decoding. A smaller final message still holds its full reservation through output. Streaming endpoints charge no buffered bytes and enforce the same decoded limit while reading or draining.

A connection slot bounds accepted connections. An active request can also require a permit for its endpoint and one for the entire plan. Acquire the required permits and byte credit before Continue. On failure, return any partial grant and refuse the request without queueing. When serving several connections through a hosted API, reuse the same plan to share its in-flight counts. Distinct plans can share a byte budget without sharing request counts. The byte accounting argument below covers the chosen charge. It does not prove the concurrency gates.

Consider a listener with three bytes per request and four bytes in total.

```mermaid
sequenceDiagram
    participant A
    participant S as Listener
    participant B
    A->>S: Content-Length 2, Expect
    S-->>A: 100 Continue
    Note over S: 2 free
    B->>S: Chunked, Expect
    S-->>B: 503 and close
    Note over S: 2 free, chunked needs 3
    B->>S: New connection, Content-Length 2, Expect
    S-->>B: 100 Continue
    Note over S: 0 free, a GET still fits
    A->>S: ab
    S-->>A: 200 with ab
    Note over S: 2 free after output
```

[RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1) requires an immediate decision for an applicable Continue expectation. [§15.6.4](https://www.rfc-editor.org/rfc/rfc9110#section-15.6.4) defines 503 for temporary overload. [RFC 9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3) requires complete consumption or closure before reuse. The following charging algorithm is our local policy.

1. Validate the head. A fixed length above the individual limit gets 413, even under pressure. For a valid request, charge its declared length, zero for no content, or the whole per-request limit for chunked input. The final decoded size is unknown at admission.
2. Atomically reserve that charge before sending 100 or decoding the body. If it cannot fit, return 503 with zero length and close. Do this even without Expect. Do not queue while holding another reservation. Bodyless requests can progress when only the byte budget is full.
3. Keep the charge while reading, dispatching and writing. Release exactly once when the exchange finishes or aborts, before processing a successor. This includes an interrupted read, rejection during decoding or failed write. Transport read-ahead may already contain input.
4. Maintain both `held ≤ capacity` and `free + held = capacity`. A lost reservation can satisfy the first forever.

| Public entry | Charge and release | Boundary |
| --- | --- | --- |
| [C# ListenAsync](../src/csharp/HttpServer.cs) | [Compare-exchange](../src/csharp/RequestBodyBudget.cs) and release or transfer of the reservation in [Session](../src/csharp/Server.cs) | `MaxBufferedBodyBytes` is shared per listener. Separate `ServeConnectionAsync` calls have separate counters. One `BodyBudget` can span any number of listeners and calls. |
| [Blood listen](../src/blood/listener.blood) | Shared weighted semaphore and [deferred return](../src/blood/application.blood) | `max_buffered_body_bytes` spans scoped workers. A `RequestBodyBudget` spans every listener and protocol started through it. |
| [Rattle Server](../src/rattle/src/lib.rs) | Atomic checked subtraction and a guard released on drop | `max_buffered_body_bytes` spans calls using that Server, including `serve_connection`. |

[Lean](../lean/BodyBudget.lean) proves conservation and the exact admission condition over arbitrary sequences of atomic charges and releases in any order. If each live request stays within its own charge, the total decoded content fits. Release consumes one matching charge. The proof assumes the implementation actually performs these transitions. It does not establish request identity, compiler correctness or cleanup on every exit.

[Admission.tla](../tla/Admission.tla) explores three competing decisions, including reads that fail and writes that finish. A decision using an old snapshot admits too much. Early return and failure to return a charge break accounting. With only the upper bound and eventual completion, the leaking server passes. See the [portable controls](../conformance#3-connect-an-implementation-to-a-proof) for assumptions and commands. The [socket checks](../tests/library/admission.py) exercise competing heads and paused producers in all three public libraries. Their interleavings are samples.

These reservations apply to buffered handlers. The [streaming handlers](REQUEST-END.md) in all three libraries read into application memory and take no decoded-body reservation. Each charge counts decoded content once. Copies, application-owned memory after the exchange, request heads, transport buffers and responses require [separate accounting](#what-can-a-connection-hold-besides-its-body). A handler that outlives its deadline [keeps its charge](#what-if-the-handler-outlives-its-deadline). See the [four-upload measurements](../bench/UPLOADS.md).

### What if one process runs several listeners?

A limit per listener is not a limit for the process. Two listeners with the 128 MiB default can reserve 256 MiB, and a host that serves each connection separately gets a new limit every time. A server may therefore accept a budget created by its host. The rule above is unchanged. `held` is now the sum over every server given that budget, so a charge on one listener can cause a 503 on another.

Sharing removes isolation. One listener can take the whole budget and starve uploads on the rest, though a request without a body still needs no charge. A host that wants both a total and a guaranteed share should give separate budgets that add up to the total. C#, Blood and [native Rattle](../src/rattle/README.md#sharing-a-buffered-request-budget) support host-supplied budgets. The [shared driver](../tests/library/body_budget.py) checks the same capacity across listeners and hosted transports in Blood and Rattle.

### What if two generations need the same connection slots?

Stopping accepts leaves work in flight. Suppose a listener reserves two slots and still has one busy connection. Refunding both slots at the stop signal would let two hosted streams start. Three connections would then occupy a budget of two.

A host may give several listeners and hosted streams one fixed capacity. At each admission or release,

```text
free + sum(MaxConnections for each reserved listener) + reserved hosted streams = capacity
occupied service slots ≤ capacity − free
```

Reserve the whole listener pool atomically before binding or accepting. A separately hosted stream reserves one before HTTP I/O. When the charge cannot fit, leave the balance and the borrowed transport alone. Report refusal to the host immediately. There is no HTTP exchange to answer with 503. Return the same charge once on setup failure or when the owner finishes. A listener must stop accepting and finish its slots, including transport teardown, before release. Overlapping generations need room for both pools.

This gives each started listener its full share and keeps the shared counter off the accept path. Idle slots stay with that listener. Revisit sharing idle capacity if a required workload loses service for that reason. Kernel queues, open descriptors, buffered bytes and callbacks that outlive a connection need separate limits.

[C#](../src/csharp/ConnectionBudget.cs) opts in per options object and leaves borrowed streams open. [Blood](../src/blood/README.md#how-many-connections-can-several-listeners-own) opts in on the shared request body budget. A Blood listener reserves `connections`, including parked peers, even with fewer workers. Refusal closes a moved descriptor and returns `EAGAIN`. The host retains its original listening socket and queue.

[Native Rattle](../src/rattle/README.md#sharing-connection-slots) attaches the reservation to the server. A graceful stop keeps it until the workers have joined. A retained shutdown handle carries no slots. An ordinary listener with a shared budget admits only one serving pool at a time. Listener shortfall returns `WouldBlock`. A hosted call returns `None` before HTTP I/O on shortfall, dropping a moved transport. The normal path drops the reader and its transport before refunding the slot.

[Lean](../lean/ConnectionBudget.lean) proves the inequalities for histories of atomic reservations with local slot limits and one release per finished owner. [Vigil](vigil/connection_budget.vigil) checks a [live five-slot example](../tests/server/admission/connection_budget/) and four broken policies. The checks cover the participating owners in one process. Hosts must arrange limits for other processes and any other transports.

### Does returning the charge return the memory?

The budget counts bytes a request may hold. It says nothing about what the process keeps afterwards. We sent a 16 MiB upload on each of 32 Blood connections, one at a time. The budget never held more than 16 MiB, but the process ended at 552 MiB and stayed there with every connection closed.

It was not a leak. The Blood runtime raises an allocator setting so that freed blocks up to 32 MiB stay with the thread that used them. Every worker kept its largest upload. The library now reserves 34 MiB of address space once a buffered body passes 256 KiB. Blocks that large are mapped separately and go back when dropped, and only the pages that hold data use memory. The same uploads now end near 10 MiB.

| Body | CPU per upload before | After |
|---|---:|---:|
| 200 KB | 33 µs | 33 µs |
| 300 KB | 47 µs | 113 µs |
| 1 MiB | 225 µs | 438 µs |
| 16 MiB | 5.0 ms | 7.3 ms |

These are medians of five short loopback runs on a shared machine. The kernel must supply fresh pages for each large body. The library cannot do this for a response body that the handler builds in memory. A worker keeps up to its largest one, so [stream](../src/blood/README.md) large responses. Setting `MALLOC_MMAP_THRESHOLD_=131072` for the process returns those too. In [a trial](../bench/blood/large_blocks/) that took the memory at rest from 55 to 5 MB and added about 40% CPU to each upload of 1 MiB or more. Trimming the heap from the library left 45 MB.

The reservation is address space, so it counts against `ulimit -v` and against a host with strict overcommit (`vm.overcommit_memory=2`), 34 MiB for each large upload in progress. We have not tested either setting.

**In Rattle** the allocator keeps freed blocks from about 256 KiB on in one cache for the whole process. After uploads of 4 MiB, eight at a time, it kept [58 to 68 MB](../bench/soak/rattle/worker_recovery/ceiling/), however many workers there were. Now a worker that has handled a message of 256 KiB or more leaves the time when that message is gone, unless a time is there already. [The keeper](../src/rattle/src/room.rs) returns the cache 500 ms after that time, so at most twice a second, also while uploads go on. The same uploads leave 3.7 MB. The first large message after such a pause needs new pages, which takes a 4 MiB upload from 2.4 to about 4.3 ms. A handler that reads an upload in pieces, or that builds large values of its own while its reply is small, does not count as large. [large_blocks.vigil](vigil/large_blocks.vigil) states the rule, and [a test](../tests/library/large_messages.py) measures the native server. The builds before each part of the rule fail it.

**In C#** the server keeps its own [stock of blocks](../src/csharp/BodyBlocks.cs) that receive uploads, of 8 to 128 KiB. Before, .NET's shared pool held them, and a burst of uploads [allocated many of them again](../bench/csharp/uploads/#does-the-next-burst-find-its-blocks). A new block starts cleared, and a returned one is cleared while it still has one owner. Each CPU has its own shelf of them, because [one lock for all made uploads wait](../bench/csharp/uploads/#does-the-next-burst-find-its-blocks), and looks on the others when its own is empty. The stock holds at most 128 blocks of each size on up to four CPUs, 31 MiB in all, and 32 per CPU beyond that. Every 10 seconds a timer takes the blocks that no upload needed since its last visit, so an idle server is empty after two visits. Memory it lets go returns to .NET, which decides when the system gets it back. [body_blocks.vigil](vigil/body_blocks.vigil) states the rule, and [the test](../tests/library/csharp/BodyBlocksChecks.cs) rejects [eleven broken builds](../evidence/check-long-replies.py).

### What can a connection hold besides its body?

How much extra process memory does another connection use? The
[original runs](../bench/connection_ceiling/) and the later
[native Rattle measurement](../bench/connection_ceiling/rattle/) compare
32 and 160 connections. Each large request head and trailer section
fills the 65,536-byte limit. The single-section checks require rejection
of one more byte. The last row includes about 63 KiB of response fields
created by the handler. For each state we show the larger slope across
two field shapes where available.

| Added memory per connection | C# live heap | C# RSS | Blood RSS | Native Rattle RSS |
|---|---:|---:|---:|---:|
| Idle after one small request | 19 KiB | 24 KiB | 111 KiB | 0.72 KiB |
| Idle after a 16 MiB upload | 16 KiB | 152 KiB | 119 KiB | Unmeasured |
| Largest request head, handler running | 153 KiB | 150 KiB | 204 KiB | 294 KiB |
| Largest head and trailers, streamed reply paused | 488 KiB | 517 KiB | 478 KiB | 668 KiB |

These measurements guide sizing. The runs used different builds and
sampling methods. Native Rattle kept a fixed pool of eight workers for
idle peers and 162 for active peers. Active costs include newly touched
worker and application memory. The C# run includes strings that take
two bytes per character. None of these slopes bounds arbitrary handler
allocations or [kernel socket memory](../bench/PRESSURE.md).

### How much memory does a server need?

**Blood.** Allow the empty process, 512 KiB per worker and the body budget.

**Native Rattle.** Account for idle peers if the baseline excludes them.
At the default eight workers and 512 slots, [512 idle peers](../bench/connection_ceiling/rattle/)
after one small GET added 628–640 KiB over a warmed empty listener.
The median increase from 32 to 512 was 224 KiB. These observations do
not cover larger connection limits or reuse after large uploads.

For mixed traffic, allow the empty process, 6 MiB, 1 MiB per worker and the body budget. With the defaults of 8 workers and a 128 MiB budget, that is about 144 MiB. The 6 MiB are new: without them [four hours with 8 workers](../bench/soak/README.md#does-quiet-memory-level-off) went 4 MiB over. Rattle needs more per worker than Blood because each one keeps [0.7 MB of small blocks after ten minutes](../bench/soak/rattle/worker_recovery/ceiling/README.md#what-did-ten-minutes-of-mixed-traffic-show) for reuse, and [about 1 MiB after four hours](../bench/soak/README.md#does-quiet-memory-level-off). With 64 workers and a 32 MiB budget the rule gives 98 MiB. The highest peak in ten minutes of mixed traffic was 77.3 MiB, and 77.6 MiB in four [two-minute runs](https://github.com/davidfowl/wirelab/issues/4#issuecomment-8166143116). In four hours it was 99.4 MiB, 1.7% over. Keep the default of 8 workers: the same traffic then peaked at 38 MiB, inside the rule's 41, and gave as many replies. The ten-minute [mixed soak](../bench/soak) uses 64 workers and still holds Rattle to Blood's 512 KiB, which Rattle misses. This rule comes from measurements, not a proof.

**C#.** Set `DOTNET_GCHeapHardLimit` to 512 KiB per connection plus twice the body budget, and allow 80 MiB of process memory on top. The budget counts twice because the server collects a chunked body in blocks and then copies them into one array. With the defaults of 128 connections and a 128 MiB budget, that is a 320 MiB heap limit and 400 MiB for the process. .NET reads the setting as hexadecimal, so this one is `0x14000000`.

Our first C# rule added up live memory with no heap limit, and it was wrong. Under [mixed traffic](../bench/soak) the process reached 263 MiB where the sum was 107 MiB. The collector lets dead objects pile up until it decides to run, and only a heap limit makes it run sooner. In a container with a memory limit .NET sets one by itself.

Published with Native AOT, C# needs less besides its heap: allow 32 MiB instead of 80. We chose that after [16 short runs](../bench/soak/README.md#what-makes-one-c-process-hold-more-than-another) that peaked at 69 to 81 MiB in all, and before any long one.

The 512 KiB has little to spare. With 160 connections at every limit, a heap of 512 KiB each served them all and 448 KiB each did not. An upload that does not fit then fails and [closes its connection](../src/csharp/Http11/README.md#what-if-the-server-itself-fails-on-a-connection). Add the memory your handlers use.

**How does that compare?** We read the pinned sources and did not run their tests.

| Server | Default limit on request fields | What it does with a large body |
|---|---|---|
| nginx | [Four 8 KiB buffers](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_core_module.c#L3632-L3634) after a first 1 KiB one | Keeps [two pages](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_core_module.c#L3935-L3937) by default and writes the rest [to a file](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request_body.c#L562-L590) |
| Kestrel | [32 KiB](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/KestrelServerLimits.cs#L26) | Streams it. Unread input [stops at 1 MiB](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/KestrelServerLimits.cs#L20), and [a test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/FunctionalTests/MaxRequestBufferSizeTests.cs#L115) checks that the client is paused |
| Go | [1 MiB](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1022) | Streams it to the handler |
| Ours | 64 KiB, and another 64 KiB of trailers | Buffers it under the shared budget, or streams it if the handler asks |

Our buffered handlers are the exception. nginx needs no process-wide body budget because it spills to disk, and Kestrel and Go leave it to the application. That is why a deployment of ours has to size the budget, and why large uploads should use the streaming handler.

### What if the handler outlives its deadline?

A C# deadline ends the exchange. It cannot stop the handler. Suppose a handler ignores its cancellation token and waits forever with a 16 MiB body. The server used to close the connection and return the charge while the handler still held the bytes. Repeated requests could fill memory with the budget reading as free.

The exchange holds the charge through the last write. The application needs it while a handler or response producer is running. The budget gets the bytes back when both finish. This is a local resource policy.

The C# server uses one slot per connection. A producer can only start after its handler returns. When either suspends, the server records the original task. A cancelled wait can finish first. In that case [cleanup](../src/csharp/Server.cs) hands the refund to a [continuation](../src/csharp/ServerApplication.cs) that observes the task, including a late fault. An inline call skips the slot. This [saves 152 managed bytes](../bench/csharp/request_cost/hosted/README.md#what-does-the-handler-wrapper-cost) per nonempty buffered request in the inline probe.

| Moment | Connection | Budget |
|---|---|---|
| The deadline passes, the handler keeps running | Closed | Still charged |
| The handler returns or throws | Already closed | Returned |
| The handler never returns | Closed | Charged for the life of the process |

The last row is deliberate. A leaking handler now causes 503 for new uploads instead of unlimited memory use, and requests without a body still run. Monitor the free bytes and fix the handler. A body that the application stores after its handler returns is outside this rule, because the server cannot see it.

**Why a correct counter can still refund too early.** Give a handler three bytes out of four. After cancellation, one byte should remain free. Returning all three is a valid counter operation and still satisfies conservation. [Lean](../lean/BodyBudget.lean) exhibits that case in `Lifetime.counterAlone`. The separate `Lifetime.refunds` theorem counts refunds over any finite history of serial operations on one reservation. The count is zero while the exchange or an observed pending task owns the bytes, and exactly one after both finish.

Run `python conformance/check.py --lean`. Crediting the bytes at cleanup while a task runs, or losing the deferred refund, breaks the lifetime proof. Conservation survives both changes. The model assumes cleanup follows the final transport operation and settlement means the original task's completion was observed. It cannot prove that the C# code follows those steps, that a handler eventually returns or that the scheduler runs a continuation. [The implementation checks](../tests/library/README.md#one-request-body-budget-for-several-c-servers) test both orders of completion. With overlapping handlers the single slot would be insufficient.

Kestrel avoids the question by [awaiting the application](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpProtocol.cs#L700) without a handler deadline. This is from reading its source. Blood and Rattle call the handler on the connection's own worker, so the exchange cannot end first.

### What if a cancelled GET keeps running?

A bodyless GET takes no upload bytes. Its handler can still own an
application buffer or a pending operation after the host stops waiting.
A connection limit alone lets a replacement spend that memory again.
Sharing a request limit across participating hosts keeps the old task
accounted for even when the replacement uses a different endpoint plan.

| Owner | When it takes capacity | When it gives capacity back |
|---|---|---|
| Hosted connection | Before HTTP I/O | The hosted call ends |
| Buffered body | Before Continue or body processing | Both exchange cleanup and observed application completion |
| Admitted request | Before Continue or dispatch, including GET | Both exchange cleanup and observed application completion |

The [C# implementation](../src/csharp/Endpoints.cs) tries each configured
limit in order, from route to plan to shared request budget. If a wider
limit or the body budget cannot fit, undo the earlier acquisitions.
Do not queue the request. For an otherwise admissible request, send a
closing 503 before any 100 response (RFC 9110 §§10.1.1 and 15.6.4).
A pending task keeps the same permit through cancellation. A late fault
counts as completion. A task that never finishes keeps its permit.

This trades availability for a hard count. Sharing the last permit can
refuse a health GET too. Use a separate budget for work that needs
independent capacity. If each admitted request can hold at most B bytes
of private application data, N permits bound that part by N × B. The
host must enforce B and account separately for retained data and work
started outside the returned task.

[Lean](../lean/BodyBudget.lean) counts one refund per grant after both
owners finish under the lifetime assumptions above. The [Vigil model](vigil/request_budget.vigil)
and [compiled probe](../tests/server/admission/request_budget/) check
one connection, one request permit and a replacement POST.

### Can another request release a paused response?

A handler can finish before its response producer does. Suppose a listener accepts at most three content bytes per request and four across all requests. Client A sends `abc`. Its producer promises three bytes and writes `a`, then waits for a signal from another handler. Releasing the charge when the first handler returns would allow too much content. Holding it forever would deny later requests.

| Observation in order | What the test learns |
| --- | --- |
| A's client receives the first byte | The response has started. The producer must still account for two bytes. |
| B asks to send two bytes with Expect and receives 503 | Fewer than two bytes are available. |
| C asks for one and receives 100 | Exactly one byte was available. C keeps its reservation. |
| A bodyless GET releases A | A zero-byte request must be able to run even with no free content budget. |
| A sends `bc` and closes, or the producer fails and the client gets EOF after `a` | Complete and incomplete responses have different wire outcomes. Both must release the reservation. |
| D asks for three and receives 100. E asks for one and receives 503. | Exactly three were available. A leak fails the first check. A double return fails the second. |

[BodyBudget.probes](../lean/BodyBudget.lean) establishes both observations for any natural number of free bytes and any debit operation satisfying the [adapter contract](../conformance/Adapter.lean). The theorem assumes a refusal changes nothing and no other request changes the balance between probes. A passing network test cannot prove those assumptions or identify which reservation was released.

There is a second resource in the experiment. A free connection slot cannot make progress if its socket event thread is blocked. In the [.NET experiment](../bench/csharp/DISPATCH.md), synchronous waits with inline completions stalled two of eight other clients on this host. One of the other six could have answered a health check throughout the stall.

[Dispatch.tla](../tla/Dispatch.tla) gives one independent request a different event loop. The others share the waiting callback's loop. With weak fairness for the finite set of work actions, the normal model visits 20 states. Both a blocked event loop and a rule refusing zero-byte work at zero balance deadlock. Releasing the charge early, losing it on abort or returning it twice breaks the expected grants. Omit the invariant against excess grants and TLC accepts a double return.

Replay [the same two schedules](../conformance#buffered-admission-adapter) with a new implementation. The C# adapter awaits a semaphore. Blood and Rattle occupy a test worker and allow a different worker to signal it. These fixtures require spare execution capacity. They make no progress claim if every worker waits on a request that can only run on those same workers.

### When can a reader allocate the declared size?

Even a listener with perfect accounting could allocate 16 MiB after one byte arrived. In the C# buffered reader, an initial allocation up to 8 KiB can use the declared size immediately. Above that threshold, a growth decision may allocate the private array only when the missing bytes fit within the number already staged. A chunked upload has no declared final length. It keeps blocks until decoding completes.

[BodyStorage](../lean/BodyStorage.lean) makes the initial allowance a parameter. The [compiled check](../lean/BodyStorageIL.lean) verifies the C# decision at 8 KiB. A separate obligation covers copying the full blocks and only the valid part of the last one. The [portable echo checks](../conformance#storage-and-reuse) exercise that boundary on all three implementations. The [C# measurements](../bench/csharp/uploads) cover array lifetime and the cost of block sizing. Blood and Rattle have their own allocation strategies.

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

The model checks an abstract scheduler. It does not prove OS scheduling, enforce deadlines, verify resource ownership in compiled code or bound tail latency. The socket test samples real executions. The [finite queue test](../bench/RECOVERY.md) adds competing waiters and one paused reader. Sustained load, cancellation, shutdown and process budgets remain open. Size the body and connection limits together.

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

## When can a client send again?

Suppose the application calls GET twice. The first response is exactly

```text
HTTP/1.1 200 OK\r\n
Content-Length: 1\r\n
Connection: close\r\n
\r\n
x
```

The first call returns 200 and one byte. The outstanding queue is empty. Should the next GET go on this connection? [RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) forbids it. A test that closes the server socket immediately can miss a client that waits for EOF to make the decision. The [portable origin](../conformance#client-library-adapter) keeps the socket open and observes whether the client sends anything else.

For the [buffered client API](../examples/client), take one request and suspend further sends until its reply is complete. Apply the following rule to events observed before the next send.

| What the reader observed | Return to the caller | Permit a successor |
| --- | --- | --- |
| Permitted 1xx other than 101 | Keep waiting with the original method | No |
| Complete self-delimited final response, persistent connection | Final response | Yes, if no suffix was read ahead and the [socket is quiet](#what-if-the-peer-sends-a-reply-nobody-asked-for) when the next send starts |
| Complete response with close, or body delimited by EOF | Final response | No |
| Complete final response to a request that [said close](#how-does-a-caller-say-that-a-request-is-the-last) | Final response | No |
| Incomplete message, invalid framing, unsupported switch or failure during I/O | Failure | No |
| Unsolicited bytes already buffered after a complete final response | Preserve the completed response | No |

[ClientReuse.exactly](../lean/ClientReuse.lean) derives the first reusable point from the [general queue machine](../lean/Outstanding.lean). Any number of accepted informational replies followed by one persistent final reply is necessary and sufficient in this model. [ClientReuse.suffix](../lean/ClientReuse.lean) excludes every extra event before a new send. A configured limit turns the first excess informational response into a fault.

The event boundary is an assumption. With GET and an empty chunked 205, the reader must consume the last chunk and trailers before reporting completion. With HEAD and a length, it must stop after the head. The [wire cases](../conformance/cases.json) exercise both decisions. The [deterministic C# stream](../tests/library/csharp/ClientChecks.cs) also supplies two replies in one read for one request. Bytes that have yet to reach the reader and races with a peer closing an idle connection remain outside the proof.

### What if the peer sends a reply nobody asked for?

The clients read 8 KiB at a time. Suppose the first response is exactly 8192 bytes long and a second response follows it at once. The reader's buffer is empty when the first exchange ends. The extra bytes wait in the socket. Until December 2026 all three clients then sent the next request and returned the waiting bytes as its reply ([#185](https://github.com/davidfowl/wirelab/issues/185)). At 8191 or 8193 bytes the buffer held something, and they closed.

Now each client also looks at the socket before every use of a connection after the first. This covers a send, a download, an upload, a pipeline, a tunnel and an upgrade. If a read would return bytes, an error or the end of the stream, the client closes the connection and sends nothing. The caller gets an error and can safely try the request on a new connection.

| Client | How it looks | What the caller sees |
| --- | --- | --- |
| C# | `Socket.Poll` with no wait | `IOException`, and `CanSend` is false |
| Blood | One nonblocking receive | No reply, and `can_send` is false. `HandoffResult.Refused` for a tunnel or upgrade |
| Rattle | `poll` with no wait | `ConnectionAborted`, and `can_send` is false |

The look costs one system call per request after the first. On the test machine that call took 0.13 to 0.18 microseconds on a quiet loopback socket. Over 20,000 requests we could not see a difference in client CPU time above the noise. The first use of a connection is not checked, because a server may refuse a connection with a reply before it reads anything.

Some cases stay open.

- **Bytes still on their way.** A reply that arrives after the look and before the real one is taken as the reply. No client can tell the two apart, since HTTP/1.1 responses carry no request identifier.
- **An idle connection.** We look only when the next request starts. Go [keeps a read waiting on an idle connection](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport.go#L2076-L2095) and nginx [peeks when a kept connection becomes readable](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_upstream_keepalive_module.c#L414), so both can close it sooner. We read that code and did not run it.
- **Other transports.** A C# `Stream` that is not a `NetworkStream` cannot answer the question. Only bytes already in the client's buffer then prevent reuse, as before. A Rattle `ClientTransport` can implement `unread`. Its default says no.

The [public test](../tests/library/client_reuse.py) sends both responses at once at 8192, 16384 and 65536 bytes and at one byte either side. It also lets the peer act while the client is idle.

### How does a caller say that a request is the last?

[RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) asks a sender that intends to close to say so. Otherwise the server keeps the connection until its idle limit. The clients own the `Connection` field and refuse it among the caller's headers, so each request has an option instead.

| Client | Option |
| --- | --- |
| C# | `new ClientRequest("GET", "/") { Close = true }` |
| Blood | `wire.ClientRequest { method: "GET", target: "/", close: true }` |
| Rattle | `request.close = true` |

The library writes `Connection: close` after the caller's headers. It works with a send, a download, an upload and `Expect: 100-continue`. An interim response does not end the exchange. After the final response the client closes the connection and refuses another send. The response cannot change that, even if it says `keep-alive`.

- **In a pipeline** the option may be set on the last request only. On any other request the whole batch is refused before a byte is written, and the connection stays usable. RFC 9112 §9.6 forbids a request after one that says close.
- **A tunnel or an upgrade has no such option.** Those calls take no request object. An upgrade writes `Connection: Upgrade` itself, and asks to keep the connection for another protocol. Either call ends HTTP on the connection, whether the peer agrees or not.

The option is a signal to the server. It does not change how a response is framed. The [public test](../tests/library/client_close.py) compares the bytes of four kinds of request on all three clients, with a peer that never closes first.

## What if the upload is still running?

To test the boundary at every response byte, follow [EOF and the second send](CLIENT-EOF.md). It includes the case where a streaming reader has seen all content but still needs the trailer terminator.

The table above assumes a finished request. HTTP/1.1 also permits both directions to make progress at once. Once the request head is written, an error may arrive before the sender finishes. The following two waits would deadlock if the client waited for the error body before stopping the upload.

```mermaid
sequenceDiagram
    participant C as Client
    participant S as Origin
    C->>S: POST with 8 MiB declared
    C->>S: First 64 KiB
    S-->>C: 103 Early Hints
    Note over C: Keep writing
    S-->>C: 413 with Content-Length 4
    Note over S: Wait for end of input before sending content
    C->>S: Stop writing and send FIN
    S-->>C: full
    Note over C: Join writer, deliver 413, retire connection
```

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) recommends monitoring for errors and stopping when the peer indicates refusal and closure. We adopt a conservative rule on the concurrent send path. Treat any valid 4xx or 5xx as a refusal even without an explicit close field. A 103 cannot terminate the request. An early 200 can start an echo and still require the entire upload. Ordinary final responses below 400 require a successful write. A partial response always fails.

Two questions determine different outcomes once the writer has settled.

| Outcome | Necessary and sufficient conditions for this profile |
| --- | --- |
| Can the application receive the final response? | The reply is valid and complete, and either the upload succeeded or we stopped on refusal. |
| Can the client send again? | The reply is valid and complete, the upload succeeded, no refusal stopped the writer, the peer permits persistence and there is no unsolicited suffix in the buffer or, at the next send, in the socket. |

[UploadPolicy.delivery and reuse](../lean/UploadPolicy.lean) prove the corresponding event rules. The caller must report a truthful write result and classify close and read-ahead correctly. The [compiled checks and counterexamples](../evidence/DUPLEX.md#public-client-connections) separate the stop rule from the I/O actions around it.

## What if the reply arrives before the upload starts?

A client announces five bytes and sends `Expect: 100-continue`. The origin sends 200 with a two-byte response. Can we send the next GET after reading those two bytes?

```mermaid
sequenceDiagram
    participant C as Client
    participant S as Origin
    C->>S: POST head, length 5, Expect
    alt Final arrives while waiting
        S->>C: 200 head, length 2
        C->>S: FIN, zero content bytes
        S->>C: ok
        Note over C: Deliver 200 and retire connection
    else Grant or silence between heads
        opt Grant
            S->>C: 100 Continue
        end
        C->>S: Exactly five content bytes
        S->>C: 200 head and ok
        Note over C: Apply ordinary reuse checks
    end
```

Both callers receive 200 and the bytes `ok`. Only the second exchange accounts for the five declared request bytes. In the first, a subsequent GET could still be consumed as request content. The public clients retire that connection. If the body write has already started, apply the [concurrent upload rule](../evidence/DUPLEX.md#public-client-connections).

[RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1) permits proceeding without a 100. We choose a finite wait that starts after the head. The [public API](../examples/client#waiting-for-100-continue) exposes the duration.

| Observation while waiting | Action | Informational budget |
| --- | --- | --- |
| Complete acceptable 100 | Start once | Spend one |
| Complete acceptable 102–199 | Keep the same deadline | Spend one |
| Any further informational response after the limit, a closing 1xx or an unexpected 101 | Fail and retire | No further processing |
| Final response | Suppress the body, end TCP output, validate the reply, retire | No slot required |
| Timer expires between heads with exchange time left | Start once | Preserve remaining count |
| Timer expires during a head | Finish the head under the ordinary deadline | Decide on completion |
| Failed read, cancellation, invalid framing or expired exchange | Fail and retire | No further processing |

Neither a late 100 nor a duplicate starts a second writer. Each still uses a slot. A 417 goes to the application with no automatic retry. These rules depend on what the reader has observed. Bytes in flight can cross the timeout. See the [proof boundary and controls](../evidence/EXPECT.md#waiting-in-the-public-clients) and [thirteen portable schedules](../conformance#waiting-for-100-continue).

## What about a client that stalls halfway through a request?

This is about its **connection**. Rattle's workers are [free while a request is slow](#what-if-the-request-itself-is-slow).

The idle rule above only closes a connection that has sent nothing of its next request. A client that sends half a head and stops keeps its slot until the head deadline, 10 s. We decided not to close such a connection early for a waiting client ([#77](https://github.com/davidfowl/wirelab/issues/77)).

- **The time is already short.** nginx waits 60 s for a head and Apache 20 to 40 s. Cutting ours short would gain a waiting client a few seconds.
- **It can hurt honest clients.** A client on a slow link that is halfway through its head looks the same as an attacker.

What remains exposed: one address can still open every slot and stall on each. The defense is a [limit per client address](#can-one-address-take-all-the-slots).

Four [Vigil scenarios](vigil/README.md#how-do-we-use-it-in-wirelab) ask these questions of a model: [ninth](../vigil/models/ninth.vigil) for a newcomer outside a full listener, [slow](../vigil/models/slow.vigil) for which stalled reader gives up its place, [credit](../vigil/models/credit.vigil) for body credit and the memory behind it, and [workload](../vigil/models/workload.vigil) for 200 clients at once. Their policies have round numbers where this page has our limits.
