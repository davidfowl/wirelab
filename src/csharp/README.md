# HTTP/1.1 in C#

Use the [Http11 library](Http11) with your own [request handler](../../examples/csharp) or [client](../../examples/client#c-on-net-11). The library and command-line fixture share the parser and body reader.

See [how the buffered reader preserves line boundaries](../../evidence/LINES.md#can-the-c-reader-skip-the-byte-loop) and [what it costs](../../bench/csharp).

## Where the application starts

The [library project](Http11/Http11.csproj) lists its protocol sources explicitly. The public [buffered adapter](ServerApplication.cs) forwards the method, target, ordered headers, decoded body and trailers to your handler. [ServerOptions](ServerOptions.cs) controls connection limits and timers. A handler that registers no route for `/health` gets the same request as it would for any other path.

[FixtureApplication.cs](FixtureApplication.cs) owns the example routes, resource state, conditional requests, ranges and switch policy. [FixtureStreaming.cs](FixtureStreaming.cs) supplies a body destination for the streaming echo. [FixtureOptions.cs](FixtureOptions.cs) holds the standalone program’s addresses and timing defaults. The library excludes these files and the command-line clients. [The separation test](../../tests/library/separation.py) inspects the compiled library and exercises a handler over TCP.

## Protocol fixture

Run `dotnet run --project src/csharp -c Release -- serve` from the repository root with .NET 11. The server listens on `127.0.0.1:18094`.

[Program.cs](Program.cs) dispatches commands. A single `Wire` instance owns the stream, cancellation token and unread bytes for each connection. Its methods live in partial class files.

- [Server.cs](Server.cs) owns admission, request parsing and body delivery. Follow `Session` into the application’s `Prepare` and `RespondAsync` methods.
- [Wire.cs](Wire.cs) buffers reads and recognizes CRLF. [Target.cs](Target.cs) handles request targets and authority.
- [RequestOnce.cs](RequestOnce.cs) sends one request. [Response.cs](Response.cs) reads the response head. [FixtureExchange.cs](FixtureExchange.cs) manages pipelines. [Upload.cs](Upload.cs) coordinates the body writer with incoming responses.
- [SwitchReader.cs](SwitchReader.cs) checks CONNECT and Upgrade. [ClientHandoff.cs](ClientHandoff.cs) returns a duplex stream to the application. [Handoff.cs](Handoff.cs) owns the fixture echo and console pump.

The [generators](../../tools) produce the `.g.cs` decision tables. [Diagnostics.cs](Diagnostics.cs) exposes compiled instructions and table data to the [verification tools](../../verification).
