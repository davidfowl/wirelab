# HTTP/1.1 in C#

Use the [Http11 library](Http11) with your own [request handler](../../examples/csharp) or [client](../../examples/client#c-on-net-11). The library and command-line fixture share the parser and body reader.

See [how the buffered reader preserves line boundaries](../../evidence/LINES.md#can-the-c-reader-skip-the-byte-loop) and [what it costs](../../bench/csharp).

## Where the application starts

The [library project](Http11/Http11.csproj) lists its protocol sources explicitly. The public [buffered adapter](ServerApplication.cs) forwards the method, target, ordered headers, decoded body and trailers to your handler. [ServerOptions](ServerOptions.cs) controls connection limits and timers. A handler that registers no route for `/health` gets the same request as it would for any other path.

[FixtureApplication.cs](FixtureApplication.cs) owns the example routes, resource state, conditional requests, ranges and switch policy. [FixtureStreaming.cs](FixtureStreaming.cs) implements the echo callbacks using the library’s duplex and handoff APIs. [FixtureOptions.cs](FixtureOptions.cs) holds the standalone program’s addresses and timing defaults. The library excludes these files and the command-line clients. [The separation test](../../tests/library/separation.py) inspects the compiled library and exercises a handler over TCP.

## How do I share a request limit across applications?

Give every participating listener, endpoint plan and hosted call the same
`RequestConcurrencyBudget`. The example allows up to 16 admitted requests
across two applications. The second application can also set a narrower
limit on its plan or on individual routes.

```csharp
var work = new RequestConcurrencyBudget(16);
var first = new ServerOptions { RequestConcurrency = work };
var second = first with { MaxConnections = 32 };
```

The limit is optional. Without it, existing endpoint limits still apply.
A request holds one permit through the last write and any outstanding
handler or producer task, even if the socket has closed. When all permits
are taken the server sends 503 before `100 Continue`. This can include
bodyless requests. A fallback using the plan's capacity can also receive
503. Use `work.Available` for diagnostics.

[See the cancellation example](../../tests/server/admission/request_budget/)
for the difference between a connection slot and a request permit. Set a
separate `BodyBudget` for decoded bytes and bound your own handler storage.

## How can the host shed work?

Leave `ServerOptions.AdmissionPressure` unset for fixed limits. To try
[adaptive admission](../../spec/OVERLOAD.md), share one publisher among
listeners charged to the same CPU and memory budgets. Here are the
[test settings](../../tests/server/overload/live/), in thousandths.

```csharp
var pressure = new AdmissionPressure(low: 600, drain: 800, refuse: 950,
    recoverySamples: 3, maxAge: TimeSpan.FromSeconds(2));
var options = new ServerOptions { AdmissionPressure = pressure };

// In the host's sampling loop, once per fresh interval.
pressure.Publish(cpu: 520, memory: 810);
```

Here memory reaches Drain. The next ordinary exchange ends with a
closing response. Call `Unavailable()` if either counter fails. At two
seconds without a new reading this example uses fixed limits again.
The host owns collection and normalization. Publishing an old pair
again would make it fresh. See the [listener example](../../tests/server/overload/live/csharp/Program.cs)
for sharing a publisher between a plan and a separate listener.

## Who reads the request body?

[Session](Server.cs) chooses one of two owners before it writes
`100 Continue`. In buffered mode it finishes framing and passes
the decoded bytes and trailers to the handler. In pull mode the handler
gets an [HttpRequestBody](HttpRequestBody.cs). Returning before that
reader completes prevents reuse. The [compiled boundary check](../../tests/server/fixture_boundary/)
guards against adding test-origin modes back into `Http11.dll`.

| Example | What the fixture asks the library to do |
| --- | --- |
| `POST /stream` | Use `HttpResponse.Duplex`. The response can start before the upload finishes. A missing request trailer terminator leaves the response incomplete. |
| `CONNECT` or `GET /handoff` | Use `AcceptTunnel` or `AcceptUpgrade`. The callback reads the buffered prefix first, then the underlying stream. |
| An ignored upload | Use `DrainAsync` to validate and consume the entire body before responding. Truncation gives a final error and closes the connection. |
| A failed precondition with `Expect` | The fixture evaluates the resource before granting the upload. It withholds Continue, sends the final status and closes. Public request handlers run after admission. |

The duplex echo now uses the public writer’s deadline. After the
response starts, more upload bytes cannot extend it. The handler
deadline also applies to an ignored body read in pull mode. See the
[deadline rules](../../spec/TEARDOWN.md).

## Replying with a file

```csharp
var file = File.OpenHandle(path);
return HttpResponse.File(file, offset: 0, checked((int)RandomAccess.GetLength(file)));
```

The server closes the file. On Linux the kernel sends it without a copy. Never use a path from the request without checking that it stays in your folder. See [the rules](../../spec/CONNECTIONS.md#can-a-handler-reply-with-a-file).

## Protocol fixture

Run `dotnet run --project src/csharp -c Release -- serve` from the repository root with .NET 11. The server listens on `127.0.0.1:18094`.

[Program.cs](Program.cs) dispatches commands. A single `Wire` instance owns the stream, cancellation token and unread bytes for each connection. Its methods live in partial class files.

- [Server.cs](Server.cs) owns admission, request parsing and body delivery. Follow `Session` into the application’s `Prepare` and `RespondAsync` methods.
- [Wire.cs](Wire.cs) buffers reads and recognizes CRLF. [Target.cs](Target.cs) handles request targets and authority.
- [RequestOnce.cs](RequestOnce.cs) sends one request. [Response.cs](Response.cs) reads the response head. [FixtureExchange.cs](FixtureExchange.cs) manages pipelines. [Upload.cs](Upload.cs) coordinates the body writer with incoming responses.
- [SwitchReader.cs](SwitchReader.cs) checks CONNECT and Upgrade. [ClientHandoff.cs](ClientHandoff.cs) returns a duplex stream to the application. [Handoff.cs](Handoff.cs) owns the command-line client’s console pump.

The [generators](../../tools) produce the `.g.cs` decision tables. [Diagnostics.cs](Diagnostics.cs) exposes compiled instructions and table data to the [verification tools](../../verification).
