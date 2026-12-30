# Http11 for .NET 11

For a [client application](../../../examples/client#c-on-net-11), pass an already connected duplex stream to [ClientConnection](../ClientConnection.cs). It owns the stream. For uploads the transport must support a concurrent read and write and honor cancellation. See [half-close behavior](../../../examples/client#when-the-origin-answers-during-an-upload). Await `SendAsync` with a `ClientRequest` to receive a complete `ClientResponse` with separate headers and trailers.

When a response or failure retires the connection, await the operation and check `client.RetirementError` for a separate cleanup failure. A failed automatic close preserves the response or original exception. The client cannot send again. An explicit `DisposeAsync` that starts the close reports its own error directly. [Ownership and cancellation](../../../spec/RETIREMENT.md).

Use [ClientPool](../ClientPool.cs) to send several requests to one origin at once. `ClientConnect.To(host, port)` gives it a function that [connects by host name](../../../spec/CLIENT-CONNECT.md). Or write one that opens a `NetworkStream` with `ownsSocket: true`. Without that, closing the stream leaves the socket open. It bounds, reuses and retires the connections, and sends each request at most once. Connections over any other stream are closed after one response, because the client cannot see what arrived on them while idle.

Use [PipelineAsync](../ClientPipeline.cs) to send a bounded batch of bodyless GET, HEAD or OPTIONS requests. The connection awaits one callback per complete final response. [Example and ownership rules](../../../examples/client#pipeline-a-batch).

Use [ClientUpload](../../../examples/client#stream-a-request-in-c) to stream a known prefix or a chunked request through EOF. Both request forms honor `ClientOptions.MaxRequestBodyBytes`. The caller owns the source and any unsent suffix.

Use [DownloadAsync](../../../examples/client#download-into-a-destination) to await writes to a separate caller-owned stream. Check the status before publishing the output. A failure can leave a prefix. Set `ClientOptions.MaxResponseBodyBytes` from zero through 16 MiB for both calls.

Set [`ClientRequest.ForwardAuthority`](../../../examples/client#sending-a-request-through-a-forward-proxy) to the origin authority for one cleartext HTTP request through a forward proxy.

Use [`OpenTunnelToAsync`](../../../examples/client#choosing-a-tunnel-destination) to choose a CONNECT destination separately from the connection's default authority. A closing success response is refused by default.

Use [OpenTunnelAsync or UpgradeAsync](../../../examples/client#taking-ownership-of-a-stream) for a protocol switch. On success, use the returned `ClientHandoff.Stream` for all later I/O. On a refused handshake the client closes the connection.

Use [HandshakeAsync](../../../examples/client#adding-fields-to-a-handshake) to add your own fields to a CONNECT or Upgrade, such as a WebSocket key or a proxy login, and to read the reply if the peer refuses.

Reference [Http11.csproj](Http11.csproj) as in the [example](../../../examples/csharp/Example.csproj). Set `<ServerGarbageCollection>true</ServerGarbageCollection>` in your application, as the example does. A library cannot. It [saves memory with a few busy connections and costs some with 1,000](../../../bench/csharp/collector). Set `<PublishAot>true</PublishAot>` too and run what `dotnet publish -c Release -r linux-x64` writes. The server then starts at full speed, without [the stalls of a cold process](../../../bench/soak/README.md#what-does-a-cold-c-process-do), and [holds much less memory](../../../bench/scale/README.md#c-compiled-ahead-of-time). The library builds without AOT warnings, and [its tests also run on such a build](../../../tests/library/native.py). Native AOT turns off .NET's event tracing unless you set `EventSourceSupport`. Use [HttpServer.ListenAsync](../HttpServer.cs) to start a TCP listener or ServeConnectionAsync to serve a duplex stream. The caller owns the stream and closes it after the task finishes.

The library is compiled with [runtime async](../../../bench/csharp/runtime_async), which .NET 11 still calls a preview feature. Your project needs no setting for it.

[Messages.cs](../Messages.cs) defines the handler input and output. Keep the returned memory stable until writing completes. Use [ServerOptions](../ServerOptions.cs) to configure backlog, per-phase deadlines and request limits. `MaxConnections` accepts 1 through 16,384 [asynchronous slots](../../../spec/CONNECTIONS.md) and defaults to 128. `Workers` remains an alias. The default keeps the cost of pending accepts and connection buffers modest. The ceiling is a configuration guard that allows a 10,000-connection deployment with room to grow. It is not a measured capacity guarantee. When all are taken and a client is waiting, the listener [closes the connections that have been idle longest](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot). Each sweep considers up to the oldest 32 eligible slots for closure. No worker thread is reserved for an idle socket. Cancellation is cooperative. A timeout cannot interrupt synchronous handler code.

Set `MaxConnectionsPerAddress` to a positive number to bound accepted connections per TCP peer on each listener. IPv4-mapped addresses count with their IPv4 equivalent. IPv6 peers share a limit within a /64. The charge lasts from admission through connection teardown, including idle time, pipelined requests and protocol switches. An excess connection gets one nonblocking attempt at a 503 reply and closes before the listener reads any headers. Clients might see only the close. When every slot is full, a queued client can trigger idle retirement before its address is visible.

The default is zero (disabled). A reverse proxy may be the only peer the server sees. The [counter](../AddressLimit.cs) ignores forwarded headers and is private to each listener invocation, including those on borrowed sockets. Hosts calling `ServeConnectionAsync` directly own admission.

When a listener waits for the first byte of a request, it can wait without
a rented receive array. A suspended zero-byte read returns the previous
request buffer, partial-line scratch and completed response staging array
to the shared pool with clearing requested. A buffered successor or an
active request keeps its data. The next positive-size read rents on demand.
See [idle buffer ownership and CPU cost](../../../bench/deployment/heap/sustained/).

[Three earlier 10,000-connection runs](../../../bench/connection_ceiling/README.md#how-much-do-10000-idle-connections-cost) measured about 21 KiB of additional resident process memory per occupied slot after collection. Size for your busiest request mix, socket descriptors and kernel buffers as well. On Linux the server [does not start](../../../spec/CONNECTIONS.md#what-if-the-process-may-not-open-enough-files) if the process may not open that many files. Each connection can still hold [large headers and trailers](../../../spec/CONNECTIONS.md#what-can-a-connection-hold-besides-its-body).

Use asynchronous waits in both handlers and response producers. Avoid blocking on a task or holding a shared lock while waiting for a peer. On Linux your handler starts on the thread that [waits for every connection](../../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection), which is not a thread pool thread. If it blocks, another thread takes over the waiting within a few milliseconds, so other clients are still served. At a stop the [grace period ends on time](../../../spec/SHUTDOWN.md#what-if-handlers-block-every-thread) for the others even if handlers block every thread. No runtime setting is needed or changed. To use .NET's own sockets instead, set the `AppContext` switch `Http11.PortableSockets` to `true` before the first listener starts.

`MaxBufferedBodyBytes` limits [shared request reservations](../../../spec/CONNECTIONS.md#how-much-body-data-may-a-listener-admit) on a listener. It defaults to 128 MiB. Each chunked upload reserves `MaxBodyBytes` (16 MiB by default) through completion of the response. Fixed requests reserve the declared length. A listener without sufficient capacity returns 503 and closes before granting Continue.

To cap **connection slots** across several listeners and `ServeConnectionAsync` calls, give them the same optional [ConnectionBudget](../ConnectionBudget.cs).

```csharp
var slots = new ConnectionBudget(100);
var publicSite = new ServerOptions { Port = 8080, MaxConnections = 80, ConnectionBudget = slots };
var management = publicSite with { Port = 8081, MaxConnections = 16 };
```

Running both listeners leaves four slots for separately hosted streams, even when both listeners are idle. Each hosted call holds one until it finishes. Allow room for a [draining generation](../../../spec/CONNECTIONS.md#what-if-two-generations-need-the-same-connection-slots) during replacement. A shortfall faults the task with `ConnectionBudgetExceededException` before binding, accepting or exchanging HTTP bytes. The caller keeps its socket or stream. `slots.Available` is an instantaneous count. It gives no guarantee that the next call will fit.

Each listener and each `ServeConnectionAsync` call has its own **buffered request budget** by default. Give them one `RequestBodyBudget` to cap the total across those owners.

```csharp
var budget = new RequestBodyBudget(256L * 1024 * 1024);
var api = new ServerOptions { Port = 8080, BodyBudget = budget };
var admin = new ServerOptions { Port = 8081, BodyBudget = budget };
```

`BodyBudget` replaces `MaxBufferedBodyBytes` and must fit at least one `MaxBodyBytes`. One busy listener can then use all of it and leave the others answering 503 to uploads. Requests without a body still run. A handler that ignores its deadline [keeps its charge until it returns](../../../spec/CONNECTIONS.md#what-if-the-handler-outlives-its-deadline). `budget.Available` is a snapshot for monitoring. [What the checks cover](../../../tests/library/README.md#one-request-body-budget-for-several-c-servers).

A handler can retain `HttpRequest.Body`. [BodyBuffer](../BodyBuffer.cs) stages incoming bytes in blocks and copies them into a private array before exposing them. Small fixed uploads can start directly in that array. Reuse of the connection never returns handler memory to the pool. Keeping bodies beyond the handler consumes application memory outside the listener budget. See [measurements and cleanup checks](../../../bench/csharp/uploads).

The [stateful example](../../../comparison/boundary/csharp/Program.cs) keeps request data in a concurrent dictionary. Requests on one connection dispatch serially, while separate workers may access the dictionary concurrently. The handler copies the body before retaining it.

Timeouts are independent. The header budget covers the request line and all fields. The body budget includes chunk metadata and trailers. The handler and response writer each get a separate deadline. `DrainTimeout` bounds [the wait for late bytes](../../../spec/TEARDOWN.md#why-is-there-no-byte-limit) and `AcceptRetryDelay` sets the pause after a failed accept.

[Application.cs](../Application.cs) validates the complete response head before sending it. A handler exception before commitment produces a 500 and closes the connection if the connection is still active. A failed write ends the exchange. The [response deadline](../../../spec/TEARDOWN.md#what-if-the-last-write-succeeds-too-late) covers the head, producer, body and trailer writes together. A custom stream must honor cancellation and complete outstanding operations before the connection can release their memory.

Add optional response metadata to `HttpResponse.Trailers` in order. The writer validates it before sending the head and selects chunked framing only for eligible requests. See the [handler example](../../../examples#optional-response-trailers) and [delivery rules](../../../spec/RESPONSE-TRAILERS.md#when-does-a-handler-send-trailers).

## Reading a request as it arrives

Use the three-argument handler overload on `ListenAsync`, `ListenGracefullyAsync` or `ServeConnectionAsync`. The request contains the validated head. The [reader](../HttpRequestBody.cs) owns all content and trailer access. The buffered `request.Body` and `request.Trailers` stay empty.

```csharp
using System.Buffers;
using Http11;

await HttpServer.ListenAsync(new ServerOptions(), async (request, body, cancellation) =>
{
    if (request.Path != "/count") return new HttpResponse(404);
    byte[] buffer = ArrayPool<byte>.Shared.Rent(8192);
    try
    {
        int count = 0, n;
        while ((n = await body.ReadAsync(buffer)) != 0)
        {
            count += n;
        }
        return HttpResponse.Text($"Received {count} bytes and {body.Trailers.Count} trailers");
    }
    finally { ArrayPool<byte>.Shared.Return(buffer, clearArray: true); }
});
```

Pass a nonempty destination. Read sequentially until zero, or call `await body.DrainAsync()` to validate and discard any remaining content. Only a completed reader exposes trailers. Returning with unread content causes the server to signal close. A handler cannot suppress a framing error by catching an exception. Do not use the reader after returning, including from a response producer. The server cancels and joins a read left in progress.

The streaming handler and its reads share the shorter of BodyTimeout and HandlerTimeout, starting before any 100 Continue. Every 64 KiB of content received [adds one second to BodyTimeout](../../../spec/TEARDOWN.md#how-long-may-an-upload-take) but nothing to HandlerTimeout. Raise HandlerTimeout to accept slow uploads in a streaming handler. A cancellation token cannot preempt synchronous application work. The server enforces MaxBodyBytes and its framing limits. It does not reserve MaxBufferedBodyBytes for this path. The application must bound any retained data and handle incomplete input before publishing side effects.

If the host cancels while a request-body read is pending, the server waits for the transport to release its buffer. It [checks cancellation again](../../../spec/TEARDOWN.md#what-if-a-cancelled-read-returns-bytes) before dispatching a buffered request or returning newly read bytes or trailers. The server also [checks elapsed time](../../../spec/TEARDOWN.md#can-the-last-byte-be-too-late-before-the-timer-fires) before publishing a successful result. Equality with the deadline counts as expiry, even if the timer callback is pending. A cancelled pull cannot be retried. Previously delivered bytes remain visible. Cancellation [after the final read check](../../../spec/READ-PUBLICATION.md) can leave a successful count even when the server suppresses the reply. A transport that never returns can delay shutdown.

[Why an early return closes](../../../spec/REQUEST-END.md) · [Compare allocation and CPU](../../../bench/csharp#reading-a-request-body)

## Forwarding a request to another server

`Proxy` sends a request to the origin of a `ClientPool` and returns the reply, with both bodies streamed. It removes what must not travel, writes its own fields last, and turns a failure into a status without detail. Set `ContinueOnRead`, so that the origin decides whether a client may send its body. [The rules, an example and what is missing](../../../spec/PROXY.md).

## Stopping a listener

Cancel the token passed to `ListenAsync` for immediate cancellation. To finish admitted exchanges under a shared deadline, use the [graceful shutdown policy](../../../spec/SHUTDOWN.md).

```csharp
var options = new ServerOptions { ShutdownTimeout = TimeSpan.FromSeconds(15) };
ShutdownResult result = await HttpServer.ListenGracefullyAsync(options, Handle, stoppingToken);
```

The default grace is 30 seconds. Stop closes the listener and wakes idle connections. A request already granted 100 Continue can still reach `Handle`. A pipelined successor cannot. Await the returned task before restarting. `Drained` means the slots exited before the shared timer fired. `TimedOut` means the deadline triggered cancellation. Both results describe connection ownership. Observe the handler and writer tokens and await all writes. Synchronous work can delay shutdown and a detached task can outlive the listener.

### Serving a listening socket

A host that already bound a TCP socket and called `Listen` can lend it to either listener API, with a buffered or streaming handler.

```csharp
ShutdownResult result = await HttpServer.ListenGracefullyAsync(listener, options, Handle, stoppingToken);
```

Keep the socket alive until the task returns. The server owns the accepted connections and leaves the listener open, including after grace expiry. Port, address and backlog come from the socket. Worker, request and time limits still apply. To restart in process, await the old task before passing the same socket again.

For [process replacement](../../../spec/ACTIVATION.md), the supervisor retains its own handle. On Linux set nonblocking mode before passing descriptors to children. Async accepts can change shared kernel flags. The [example child](../../../tests/library/activation/csharp/Program.cs) wraps its inherited descriptor in a `SafeSocketHandle` and disposes it after serving.

For a buffered handler that reads only selected initial fields, pass a
`HeaderProjection`. Here the handler can read every `X-Trace` on
`/import` and only `Host` on other paths. The server still validates
the entire head. Body and trailer handling stay the same.

```csharp
var fields = HeaderProjection.Select("Host")
    .ForPath("/import", HeaderProjection.Select("X-Trace"));
var result = await HttpServer.ListenProjectedGracefullyAsync(
    listener, options, fields, HandleProjected, prepareToken, timeout, stoppingToken);
```

Omit `prepareToken` and `timeout` to drain on one signal. For immediate
cancellation use `ListenProjectedAsync(listener, options, fields, HandleProjected, token)`.
Both single-signal methods can bind their own socket if you omit `listener`.
Each call builds its own handler table. Set the same `options.BodyBudget`
on overlapping calls to share a buffered upload limit across generations.

An `EndpointPlan` can borrow the same kind of socket. Build the plan once
to share body reservations and endpoint admission across listener calls.

```csharp
var plan = new EndpointPlan(options, [
    Endpoint.FixedText("GET", "/health", "ok"),
    Endpoint.Buffered("POST", "/import", HeaderProjection.None, ImportAsync,
        maxBodyBytes: 65536, maxConcurrentRequests: 4)
]);
var result = await plan.ListenGracefullyAsync(listener, prepareToken, timeout, stoppingToken);
```

Use `plan.ListenGracefullyAsync(listener, stoppingToken)` for a single stop
signal or `plan.ListenAsync(listener, cancellationToken)` for immediate
cancellation. Each invocation has its own connection limit. Four imports
can run across both listeners on this plan. Constructing a second plan
creates a separate endpoint limit. See the [overlap test](../../../tests/server/shutdown/handover/Plans.cs).

### Give existing clients time before shutdown

When a host manages the listen queue, it can ask this generation to
give up pending accepts before it closes request admission. This is
optional. The four-argument overload above still stops both together.

```csharp
using var prepare = new CancellationTokenSource();
using var stop = new CancellationTokenSource();
var serving = HttpServer.ListenGracefullyAsync(listener, options, Handle,
    stopAccepting: prepare.Token,
    handoverTimeout: TimeSpan.FromMilliseconds(25),
    stopping: stop.Token);

// On replacement, after staging the next generation
prepare.Cancel();
// Existing connections can still start requests until stop or expiry.
// Call stop.Cancel() to begin ordinary shutdown sooner.
ShutdownResult result = await serving;
```

The example interval is a host choice. It adds time before
`ShutdownTimeout`. The host can signal `stop` alone to skip preparation.
Keep the borrowed socket open until both
generations finish. A racing accept may already belong to the old
listener. Use a single owner if the generations must never overlap.

The [handover contract](../../../spec/ACTIVATION.md#preparing-a-borrowed-c-listener)
defines the boundaries. The [socket tests](../../../tests/server/shutdown/handover/)
show what happens to the first GET and to a queued client.

## Counting how exchanges end

Set `ServerOptions.Metrics` to count outcomes. The [counters](../ServerMetrics.cs) hold no request content and can be read while serving or shared between listeners.

```csharp
var metrics = new ServerMetrics();
var options = new ServerOptions { Metrics = metrics };
// Later, from any thread.
long refused = metrics[ExchangeOutcome.Overloaded];
long failedStartsOrStops = metrics.ListenerCount(ListenerOutcome.Failed);
long expiredDrains = metrics.ListenerCount(ListenerOutcome.TimedOut);
```

| Outcome | What happened |
|---|---|
| `Completed` | The response or protocol callback finished. A handler that chooses 500 or 503 still completes. |
| `Rejected` | The server refused the request, including a head or body cut short by EOF. |
| `Overloaded` | The listener had no body reservation left and sent 503. |
| `ApplicationFailed` | A handler, producer or protocol callback threw, returned an invalid response or abandoned its I/O. |
| `HeaderTimeout`, `BodyTimeout`, `HandlerTimeout`, `ResponseTimeout`, `HandoffTimeout` | That deadline elapsed. A streaming handler reports whichever of the body and handler limits is shorter. |
| `TransportFailed` | The connection broke, for example on a peer reset. |
| `Cancelled` | The host stopped the exchange. |

Each exchange counts once, for its first cause. An exchange starts when the server reads its first byte, so idle connections never count. An `IOException` from application code counts against the application unless a transport operation had already failed. Peers waiting for a free connection slot are in the kernel backlog and are not counted as overload. A graceful stop that ends as `Drained` can still have failed exchanges in these counts.

[Each listener task](../../../spec/SHUTDOWN.md#did-the-listener-fail-or-did-a-request-fail)
adds one result after cleanup. Graceful calls report `Drained` or `TimedOut`.
An immediate stop reports `Cancelled` and still throws the original cancellation.
An error escaping the listener, including a bind or cleanup failure, reports
`Failed`. A handover counts once. Synchronous validation before a task is
returned and calls to `ServeConnectionAsync` add no listener result.
Read the counters after awaiting the listener for its final totals. Shared
counters accumulate across restarts and individual reads can observe different
instants while other listeners are running.

For an ordinary exception from a committed non-duplex producer, CONNECT
or Upgrade callback, the server [samples the cause before cleanup](../../../tests/server/late_throws).
An observed host stop takes precedence. If the timer fired or the elapsed
budget reached its limit, the outcome is `ResponseTimeout` for the producer
or `HandoffTimeout` for the switch. Otherwise it is `ApplicationFailed`.
The budget includes writing the head and, for a switch, flushing it.
A producer whose token is still live when it throws retains the listener's
[staged TCP close](../../../spec/PRODUCER-CLOSE.md) even when the counter reports a timeout.

For a committed, non-duplex streaming response, a producer can throw
`OperationCanceledException` carrying the response token even when that
token is still live. If the token is live at the exception filter, the server checks
the clock for a matching token before cleanup. It counts `ResponseTimeout` if the monotonic write budget has elapsed,
including equality. Otherwise it counts as `ApplicationFailed`. A different
token with a live server token remains an application failure. The server
records the count after pending I/O and buffer cleanup. A later stop or timer
does not overwrite it. The borrowed stream caller still sees cancellation.

[Checks and altered builds](../../../tests/library#how-did-each-exchange-end)

### What if the server itself fails on a connection?

Some errors belong to neither the peer nor your handler. The likely one is `OutOfMemoryException`, which .NET throws when a large upload does not fit under its heap limit. The listener closes that connection, calls `ServerOptions.ConnectionError` and keeps serving. Such an exchange counts as `TransportFailed`. Set the callback in production, because nothing else reports these errors.

```csharp
var options = new ServerOptions { ConnectionError = error => Console.Error.WriteLine(error) };
```

The callback can run concurrently on several slots. If it throws, the listener continues. Keep it short. The slot cannot accept its next connection until the callback exits. An exception in a request handler normally produces a 500 before commitment and counts as an application failure. A caller that supplies a stream to `ServeConnectionAsync` owns the connection and receives unexpected exceptions directly.

[The recovery checks](../../../tests/library/README.md#c-slots-after-an-unexpected-error) exercise heap pressure on the library and a deliberately injected failure in a test build. When the failure occurs after reading a buffered upload but before dispatch, the listener returns the body reservation before notifying the host. A running application task can still own the bytes [after cancellation](../../../spec/CONNECTIONS.md#what-if-the-handler-outlives-its-deadline).

## Writing a response

When you know the byte count, [HttpResponse.Write](../Messages.cs) gives your callback a span in the final output buffer. Return the number of bytes written. For example, a handler can format an identifier directly into a response.

```csharp
using System.Buffers.Text;
using Http11;

static HttpResponse Identifier(Guid id) =>
    HttpResponse.Write(36, destination =>
        Utf8Formatter.TryFormat(id, destination, out int written, 'D') ? written : 0);
```

The callback runs synchronously after header validation and before the first response write. It receives exactly the declared number of bytes. The library clears the span first. A callback exception or a returned count that differs from the declared size fails before commitment. An active connection receives a single 500 and closes. HEAD reports the length and skips the callback.

* For text, `HttpResponse.Text` counts UTF-8 bytes and encodes directly into the destination. `ContentLength` is now `int?`. It is null for a stream of unknown length. `Body` holds only explicitly supplied memory and is empty for generated responses, including `Text`.
* For an existing array or memory slice, use `new HttpResponse(200, data)`. The writer may combine a small body with the headers and sends larger data from the original memory.
* `Write` and `Text` require a known length and buffer the response. They cannot stream an unbounded result. Do not retain the destination. An asynchronous transport keeps its lease until the write finishes, including during cancellation.

[What the tests and measurements establish](../../../bench/WRITERS.md)

## Sending Early Hints

For clients and intermediaries known to handle HTTP/1.1 informational responses, the handler can send a preload Link before preparing the final response.

```csharp
static HttpResponse Page(Func<CancellationToken, ValueTask<HttpResponse>> render) =>
    HttpResponse.EarlyHints("</style.css>; rel=preload; as=style", render);
```

For HTTP/1.1 the server writes and flushes the 103 before invoking `render`. For an HTTP/1.0 client it suppresses the 103 and invokes `render` under the same deadline and slot limit. Return another `HttpResponse.EarlyHints` to send a later section, or return the final response. For several links in the same section add `new HttpField("Link", value)` to its Headers. Each section owns its own fields. Repeat links in the final response if needed.

`MaxInterim` accepts 1 through 16 and defaults to 16. Any 100 Continue uses one slot. `WriteTimeout` starts with the first hint and covers all later callbacks and writes. Finish using the upload reader before returning a hint. Keep CONNECT and protocol switches separate. See [ordering, failures and limits](../../../spec/EARLY-HINTS.md).

## Accepting a protocol switch

Both options are disabled by default. This example accepts an echo protocol. It opens no outbound socket. Check application permissions before accepting a real tunnel or upgrade.

```csharp
using Http11;

var options = new ServerOptions
{
    TunnelAuthority = "origin.test:443",
    UpgradeProtocol = "chat/Ab",
    HandoffTimeout = TimeSpan.FromMinutes(1)
};
await HttpServer.ListenAsync(options, Handle);

static ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token) =>
    ValueTask.FromResult(request.Method == "CONNECT" ? HttpResponse.AcceptTunnel(Echo)
        : request is { Path: "/chat", UpgradeProtocol: not null } ? HttpResponse.AcceptUpgrade(Echo)
        : new HttpResponse(403));

static async ValueTask Echo(ServerHandoff channel, CancellationToken token)
{
    var buffer = new byte[8192];
    while (true)
    {
        int count = await channel.ReadAsync(buffer);
        if (count == 0) return;
        await channel.WriteAsync(buffer.AsMemory(0, count));
        await channel.FlushAsync();
    }
}
```

* CONNECT requires an exact configured destination with port and a matching Host. With a valid head, disabled CONNECT gets 501 and another destination gets 403. The handler can refuse with an ordinary error response, which ends the connection. Returning an ordinary 2xx for CONNECT is a handler error.
* For a permitted method (GET by default), `request.UpgradeProtocol` identifies the configured protocol only if Connection nominates Upgrade and the offer includes it. Names compare without ASCII case, versions match exactly. The server selects one layer. Changing the application header collection cannot make a request eligible.
* Both paths require another request slot and no close decision. By default, pending Expect, transfer coding and positive content length rule out switching. The library generates the 200 or 101 head. Additional validated headers are allowed. Framing fields, bodies and trailers are forbidden.

The [channel](../ServerHandoff.cs) becomes available after the complete head flushes. It uses the existing pooled receive window for read-ahead and delivers that prefix first. Await each operation. One read can overlap one write or flush. The callback borrows the channel until it returns. The server revokes access and cancels and drains abandoned I/O before releasing the receive buffer. Failures after the write starts end HTTP permanently. With `ServeConnectionAsync`, close the underlying stream after the task completes.

`HandoffTimeout` defaults to five seconds total for writing the head and running the callback. Channel operations share that deadline. Pass the supplied token to other asynchronous work. A transport that ignores cancellation can delay cleanup. See the [proof and failure cases](../../../spec/HANDOFF.md#when-may-a-server-publish-the-channel).

### Upgrading after a POST

Use `UpgradeMethods` to replace the default method list. Names match exactly, including case. To accept framed uploads, also set `AllowUpgradeWithBody`. CONNECT keeps its separate authority policy.

This example uses the `Echo` callback above. The offer is available as soon as the streaming handler starts. Read the content, or drain it if your application does not need it, before returning `AcceptUpgrade`.

```csharp
var uploads = new ServerOptions
{
    UpgradeProtocol = "chat/Ab",
    UpgradeMethods = ["GET", "POST"],
    AllowUpgradeWithBody = true
};
await HttpServer.ListenAsync(uploads, async (request, body, token) =>
{
    if (request is not { Path: "/chat", UpgradeProtocol: "chat/Ab" })
        return new HttpResponse(403);

    await body.DrainAsync();
    return HttpResponse.AcceptUpgrade(Echo);
});
```

Buffered handlers receive an already complete request. Streaming handlers must reach `body.IsComplete`, including the blank line after any request trailers. Accepting early yields a closing 500. A peer that ends a framed upload early gets a closing 400 when the reader observes EOF. With `Expect: 100-continue` and a framed upload, the server flushes 100 before reading more data. With no body to grant it skips the switch.

[Follow the byte boundary and proof](../../../spec/HANDOFF.md#can-a-post-become-a-protocol-switch).

## Streaming a response

Use [HttpResponse.Stream](../Messages.cs) when producing data requires asynchronous work or the final size is unknown. Each [WriteAsync](../HttpResponseBody.cs) waits for transport completion. Await it before producing the next segment.

```csharp
using Http11;

static HttpResponse Send(IAsyncEnumerable<ReadOnlyMemory<byte>> records) =>
    HttpResponse.Stream(async (body, cancellation) =>
    {
        await foreach (var record in records.WithCancellation(cancellation))
            await body.WriteAsync(record);
    });
```

Existing memory is borrowed until the write finishes. To format directly into a pooled segment, use the overload below. The span is valid only during the fill callback. The enclosing write can suspend.

```csharp
await body.WriteAsync(3, destination =>
{
    "abc"u8.CopyTo(destination);
    return 3;
});
```

* Supply `contentLength` to enforce an exact total. Without a length, each nonempty write is a chunk. Empty writes do nothing. The server completes the chunked message after the producer succeeds. Negotiated trailers also select chunked framing, even for a known length.
* The library validates the head and optional trailers before starting the producer. HEAD skips the producer and omits Content-Length when unknown. For 204, 205 and 304, return a bodyless response.
* The write timeout covers the producer and transport together. Honor cancellation and await every write. An exception after commitment ends the connection. The caller of `ServeConnectionAsync` owns disposal of its stream, including on failure.
* The request body remains buffered. [Exact framing and failure behavior](../../../spec/OUTBOUND.md#what-if-a-producer-suspends) include the limitations of the proof.
