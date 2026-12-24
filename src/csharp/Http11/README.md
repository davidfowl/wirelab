# Http11 for .NET 11

Reference [Http11.csproj](Http11.csproj) as in the [example](../../../examples/csharp/Example.csproj). Use [HttpServer.ListenAsync](../HttpServer.cs) to start a TCP listener or ServeConnectionAsync to serve a duplex stream. The caller owns the stream and closes it after the task finishes.

[Messages.cs](../Messages.cs) defines the handler input and output. Keep the returned memory stable until writing completes. Use [ServerOptions](../ServerOptions.cs) to configure backlog, per-phase deadlines and request limits. `MaxConnections` defaults to 128 [asynchronous slots](../../../spec/CONNECTIONS.md). `Workers` remains an alias. No worker thread is reserved for an idle socket. Cancellation is cooperative. A timeout cannot interrupt synchronous handler code.

The [stateful example](../../../comparison/boundary/csharp/Program.cs) keeps request data in a concurrent dictionary. Requests on one connection dispatch serially, while separate workers may access the dictionary concurrently. The handler copies the body before retaining it.

Timeouts are independent. The header budget covers the request line and all fields. The body budget includes chunk metadata and trailers. The handler and response writer each get a separate deadline. `DrainTimeout` bounds teardown and `AcceptRetryDelay` sets the pause after a failed accept. `HandoffTimeout` applies to a host that supports protocol switching. The buffered public adapter never switches protocols.

[Application.cs](../Application.cs) validates the complete response head before sending it. A handler exception before commitment produces a 500 and closes the connection if the connection is still active. A failed write ends the exchange.

Add optional response metadata to `HttpResponse.Trailers` in order. The writer validates it before sending the head and selects chunked framing only for eligible requests. See the [handler example](../../../examples#optional-response-trailers) and [delivery rules](../../../spec/RESPONSE-TRAILERS.md#when-does-a-handler-send-trailers).
