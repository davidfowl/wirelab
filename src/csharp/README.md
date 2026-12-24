# HTTP/1.1 in C#

Use the [Http11 library](Http11) with your own [request handler](../../examples/csharp). The library and command-line fixture share the parser and body reader.

See [how the buffered reader preserves line boundaries](../../evidence/LINES.md#can-the-c-reader-skip-the-byte-loop) and [what it costs](../../bench/csharp).

## Protocol fixture

Run `dotnet run --project src/csharp -c Release -- serve` from the repository root with .NET 11. The server listens on `127.0.0.1:18094`.

[Program.cs](Program.cs) dispatches commands. A single `Wire` instance owns the stream, cancellation token and unread bytes for each connection. Its methods live in partial class files.

- [Server.cs](Server.cs) accepts connections, parses requests, pumps bodies and writes responses. Start with `Listen` and follow `Session`.
- [Wire.cs](Wire.cs) buffers reads and recognizes CRLF. [Target.cs](Target.cs) handles request targets and authority.
- [RequestOnce.cs](RequestOnce.cs) sends one request. [Response.cs](Response.cs) reads responses and manages pipelines. [Upload.cs](Upload.cs) coordinates the body writer with incoming responses.
- [Handoff.cs](Handoff.cs) transfers the stream after CONNECT or Upgrade.

The [generators](../../tools) produce the `.g.cs` decision tables. [Diagnostics.cs](Diagnostics.cs) exposes compiled instructions and table data to the [verification tools](../../verification).
