# Http11 for .NET 11

Reference [Http11.csproj](Http11.csproj) as in the [example](../../../examples/csharp/Example.csproj). Use [HttpServer.ListenAsync](../HttpServer.cs) to start a TCP listener or ServeConnectionAsync to serve a duplex stream. The caller owns the stream and closes it after the task finishes.

[Messages.cs](../Messages.cs) defines the handler input and output. Keep the returned memory stable until writing completes. Use [ServerOptions](../ServerOptions.cs) to configure workers, backlog, per-phase deadlines and request limits. Cancellation is cooperative. A timeout cannot interrupt synchronous handler code.

[Application.cs](../Application.cs) validates the complete response head before sending it. A handler exception before commitment produces a 500 and closes the connection if the connection is still active. A failed write ends the exchange.
