# Http11 for .NET 11

For a [client application](../../../examples/client#c-on-net-11), pass an already connected duplex stream to [ClientConnection](../ClientConnection.cs). It owns the stream. For uploads the transport must support a concurrent read and write and honor cancellation. See [half-close behavior](../../../examples/client#when-the-origin-answers-during-an-upload). Await `SendAsync` with a `ClientRequest` to receive a complete `ClientResponse` with separate headers and trailers.

Use [OpenTunnelAsync or UpgradeAsync](../../../examples/client#taking-ownership-of-a-stream) for a protocol switch. On success, use the returned `ClientHandoff.Stream` for all later I/O. On a refused handshake the client closes the connection.

Reference [Http11.csproj](Http11.csproj) as in the [example](../../../examples/csharp/Example.csproj). Use [HttpServer.ListenAsync](../HttpServer.cs) to start a TCP listener or ServeConnectionAsync to serve a duplex stream. The caller owns the stream and closes it after the task finishes.

[Messages.cs](../Messages.cs) defines the handler input and output. Keep the returned memory stable until writing completes. Use [ServerOptions](../ServerOptions.cs) to configure backlog, per-phase deadlines and request limits. `MaxConnections` defaults to 128 [asynchronous slots](../../../spec/CONNECTIONS.md). `Workers` remains an alias. No worker thread is reserved for an idle socket. Cancellation is cooperative. A timeout cannot interrupt synchronous handler code.

Use asynchronous waits in both handlers and response producers. Avoid blocking on a task or holding a shared lock while waiting for a peer. With inline socket completions enabled, a callback can run on the event thread needed by unrelated requests. The [dispatch experiment](../../../bench/csharp/DISPATCH.md) reproduces this before the first write and after a body prefix. The library leaves runtime socket scheduling unchanged.

`MaxBufferedBodyBytes` limits [shared request reservations](../../../spec/CONNECTIONS.md#how-much-body-data-may-a-listener-admit) on a listener. It defaults to 128 MiB. Each chunked upload reserves `MaxBodyBytes` (16 MiB by default) through completion of the response. Fixed requests reserve the declared length. A listener without sufficient capacity returns 503 and closes before granting Continue. Hosts using separate `ServeConnectionAsync` calls manage their own shared budget.

A handler can retain `HttpRequest.Body`. [BodyBuffer](../BodyBuffer.cs) stages incoming bytes in blocks and copies them into a private array before exposing them. Small fixed uploads can start directly in that array. Reuse of the connection never returns handler memory to the pool. Keeping bodies beyond the handler consumes application memory outside the listener budget. See [measurements and cleanup checks](../../../bench/csharp/uploads).

The [stateful example](../../../comparison/boundary/csharp/Program.cs) keeps request data in a concurrent dictionary. Requests on one connection dispatch serially, while separate workers may access the dictionary concurrently. The handler copies the body before retaining it.

Timeouts are independent. The header budget covers the request line and all fields. The body budget includes chunk metadata and trailers. The handler and response writer each get a separate deadline. `DrainTimeout` bounds teardown and `AcceptRetryDelay` sets the pause after a failed accept. `HandoffTimeout` applies to a host that supports protocol switching. The buffered public adapter never switches protocols.

[Application.cs](../Application.cs) validates the complete response head before sending it. A handler exception before commitment produces a 500 and closes the connection if the connection is still active. A failed write ends the exchange.

Add optional response metadata to `HttpResponse.Trailers` in order. The writer validates it before sending the head and selects chunked framing only for eligible requests. See the [handler example](../../../examples#optional-response-trailers) and [delivery rules](../../../spec/RESPONSE-TRAILERS.md#when-does-a-handler-send-trailers).

## Stopping a listener

Cancel the token passed to `ListenAsync` for immediate cancellation. To finish admitted exchanges under a shared deadline, use the [graceful shutdown policy](../../../spec/SHUTDOWN.md).

```csharp
var options = new ServerOptions { ShutdownTimeout = TimeSpan.FromSeconds(15) };
ShutdownResult result = await HttpServer.ListenGracefullyAsync(options, Handle, stoppingToken);
```

The default grace is 30 seconds. Stop closes the listener and wakes idle connections. A request already granted 100 Continue can still reach `Handle`. A pipelined successor cannot. Await the returned task before restarting. `Drained` means the slots exited before the shared timer fired. `TimedOut` means the deadline triggered cancellation. Both results describe connection ownership. Observe the handler and writer tokens and await all writes. Synchronous work can delay shutdown and a detached task can outlive the listener.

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
