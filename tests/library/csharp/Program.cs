using Http11;
using System.Net.Sockets;

if (args is ["early-hints"])
{
    await EarlyHintsChecks.Check();
    return;
}

if (args is ["--early-hints", var hintsPort])
{
    await EarlyHintsChecks.Listen(int.Parse(hintsPort));
    return;
}

if (args is ["--duplex", var duplexPort, var duplexMode])
{
    await DuplexHost.Listen(int.Parse(duplexPort), duplexMode);
    return;
}

if (args is ["watch", .. var watchArgs])
{
    await WatchChecks.Check(watchArgs is ["portable"]);
    return;
}

if (args is ["reply-end"])
{
    await ReplyEndChecks.Check();
    return;
}

if (args is ["retirement"])
{
    await RetirementChecks.Check();
    return;
}

if (args is ["--pipeline-pressure", var peerPort, var millis, ..])
{
    await PipelinePressure.Run(int.Parse(peerPort), int.Parse(millis), args is [_, _, _, "cancel"]);
    return;
}

if (args is ["--connect" or "--pool-connect", var connectHost, var connectPort, var connectLimit, var connectDelay, var connectRule])
{
    await ConnectProbe.Run(args[0] != "--connect", connectHost, int.Parse(connectPort), int.Parse(connectLimit), int.Parse(connectDelay), connectRule);
    return;
}

if (args is ["--tls", var tlsPort, var tlsHost, var tlsRoots, var tlsSeconds])
{
    await TlsProbe.Run(int.Parse(tlsPort), tlsHost, tlsRoots, double.Parse(tlsSeconds));
    return;
}

if (args is ["--tls-apart", var apartPort, var apartRoots, var apartOther])
{
    await TlsProbe.Apart(int.Parse(apartPort), apartRoots, apartOther);
    return;
}

if (args is ["--pool", var poolPort, var poolMax, var poolIdle, var poolWait, .. var poolStream])
{
    await PoolProbe.Run(int.Parse(poolPort), int.Parse(poolMax), int.Parse(poolIdle), int.Parse(poolWait), poolStream);
    return;
}

if (args is ["--proxy", var originPort, var proxyMax, var proxyExchange, var proxyWait])
{
    await ProxyProbe.Run(int.Parse(originPort), int.Parse(proxyMax), int.Parse(proxyExchange), int.Parse(proxyWait));
    return;
}

if (args is ["--large", _, _, _, _, _])
{
    await LargeProbe.Run(int.Parse(args[1]), args[2], long.Parse(args[3]), long.Parse(args[4]), long.Parse(args[5]));
    return;
}

if (args is ["--hosts", var hostsPort, var hostsMost, var hostsEach, var hostsWait, var hostsIdle, .. var hostsRoots] && hostsRoots.Length < 2)
{
    await HostsProbe.Run(int.Parse(hostsPort), int.Parse(hostsMost), int.Parse(hostsEach), int.Parse(hostsWait), int.Parse(hostsIdle), hostsRoots is [var hostsRoot] ? hostsRoot : null);
    return;
}

if (args is ["--reuse", var reusePort, var reuseKind])
{
    await PipelineChecks.Reuse(int.Parse(reusePort), reuseKind);
    return;
}

if (args is ["--hold", var holdPort, var holdKind, var holdMs])
{
    await PipelineChecks.Hold(int.Parse(holdPort), holdKind, int.Parse(holdMs));
    return;
}

if (args is ["--fields", var fieldsPort])
{
    await PipelineChecks.Fields(int.Parse(fieldsPort));
    return;
}

if (args is ["--close", var closePort, var closeKind])
{
    await PipelineChecks.Close(int.Parse(closePort), closeKind);
    return;
}

if (args is ["--pipeline-write"])
{
    await PipelineWriteChecks.Observe();
    return;
}

if (args is ["pipeline"])
{
    await PipelineChecks.Check();
    return;
}

if (args is ["--forward", var forwardPort, var verb, var origin, var path, var forwardMode])
{
    await PipelineChecks.Forward(int.Parse(forwardPort), verb, origin, path, forwardMode);
    return;
}

if (args is ["--pipeline", var pipelinePort, var pipelineMode])
{
    await PipelineChecks.Observe(int.Parse(pipelinePort), pipelineMode);
    return;
}

if (args is ["generation-credit"])
{
    await GenerationCreditChecks.Check(Console.Out);
    return;
}

if (args is ["--outcomes", .. var listenerArgs, "listener"])
{
    await new ListenerOutcomes().Run(listenerArgs);
    return;
}

if (args is ["listener-stop"])
{
    await ListenerStopChecks.Check();
    await GenerationCreditChecks.Check(TextWriter.Null);
    return;
}

if (args is ["close-delimited"])
{
    await CloseDelimitedChecks.Check();
    return;
}

if (args is ["chunk-line"])
{
    await ChunkLineChecks.Check();
    return;
}

if (args is ["request-line"])
{
    await RequestLineChecks.Check();
    return;
}

if (args is ["span-checks"])
{
    await SpanChecks.Check();
    return;
}

if (args is ["field-names"])
{
    await FieldNameChecks.Check();
    return;
}

if (args is ["--stop-window", "before" or "after"])
{
    try { await MetricsChecks.StopWindow(args[1] == "before"); }
    catch (InvalidDataException error)
    {
        Console.Error.WriteLine(error.Message);
        Environment.ExitCode = 1;
    }
    return;
}

if (args is ["slots", var slotPort, var slots])
{
    await SlotProbe.Listen(int.Parse(slotPort), int.Parse(slots));
    return;
}

if (args is ["slots", var recoveryPort, var workers, "report" or "throw"])
{
    await SlotProbe.Recovery(int.Parse(recoveryPort), int.Parse(workers), args[3] == "throw");
    return;
}

if (args is ["body-budget"])
{
    await BodyBudgetChecks.Check();
    return;
}

if (args is ["--body-budget", var capacity, .. var ports])
{
    await BodyBudgetProbe.Run(long.Parse(capacity), Array.ConvertAll(ports, int.Parse));
    return;
}

if (args is ["response-edges"])
{
    await Simulation.ResponseEdgeChecks.Check();
    return;
}

if (args is ["producer-close"])
{
    await ProducerCloseChecks.Check();
    return;
}

if (args is ["metrics"])
{
    await MetricsChecks.Check();
    return;
}

if (args is ["request-body"])
{
    await RequestBodyChecks.Check();
    return;
}

if (args is ["--request-body", var action])
{
    await RequestBodyChecks.Serve(action);
    return;
}

if (args is ["server-handoff-lifetime"])
{
    await ServerHandoffLifetime.Check();
    return;
}

if (args is ["--server-handoff"])
{
    await ServerHandoffProbe.Run();
    return;
}

if (args is ["--server-handoff", var switchPort])
{
    await ServerHandoffProbe.Listen(int.Parse(switchPort));
    return;
}

if (args is ["--switch-failure"])
{
    await SwitchFailureProbe.Run();
    return;
}

if (args is ["--tunnel" or "--tunnel-compat", var proxyPort, var destination])
{
    await HandoffProbe.Tunnel(int.Parse(proxyPort), destination, args[0] == "--tunnel-compat");
    return;
}

if (args is ["--proxied", _, _, _, _, _, _, _, ..])
{
    Environment.ExitCode = await HandshakeProbe.Proxied(args);
    return;
}
if (args is ["--handshake", _, _, _, _, _, ..])
{
    Environment.ExitCode = await HandshakeProbe.Run(args);
    return;
}

if (args is ["--handoff"])
{
    await HandoffProbe.Run();
    return;
}

if (args is ["--handoff", var countedKind, var countedPort, var length])
{
    try { await HandoffProbe.Echo(countedKind, int.Parse(countedPort), int.Parse(length)); }
    catch (EndOfStreamException)
    {
        Console.Error.WriteLine("UnexpectedEof");
        Environment.ExitCode = 1;
    }
    return;
}

if (args is ["--handoff", var kind, var address])
{
    await HandoffProbe.Echo(kind, int.Parse(address));
    return;
}

if (args is ["--window" or "--download"])
{
    await WindowProbe.Run(args[0] == "--download");
    return;
}

if (args is ["--eof", var endpoint, var method, var count])
{
    await EofProbe.Run(int.Parse(endpoint), method, int.Parse(count));
    return;
}

if (args is ["--blocked-stop", "token" or "upload", "system" or "host"])
{
    BlockedStopProbe.Run(args[1] == "upload", args[2] == "host");
    return;
}

if (args is ["--shutdown", var bind, var milliseconds, ..] && args.Length <= 4)
{
    try
    {
        await ShutdownProbe.Run(int.Parse(bind), int.Parse(milliseconds), args.Length == 4 ? int.Parse(args[3]) : null);
    }
    catch (SocketException error) when (error.SocketErrorCode == SocketError.AddressAlreadyInUse)
    {
        Console.Error.WriteLine($"Port {bind} is already in use.");
        Environment.ExitCode = 1;
    }
    return;
}

if (args is [var port, "--dispatch", var mode])
{
    await DispatchProbe.Run(int.Parse(port), mode);
    return;
}

if (args is ["--source", _, _, _, _, _, _])
{
    await SourceChecks.Observe(args);
    return;
}

if (args is ["--source-probe"])
{
    try { await SourceChecks.CheckProbe(); }
    catch (InvalidDataException e) when (e.Message == "Oversized EOF probe") { Environment.ExitCode = 1; }
    return;
}

if (args is ["--interim", _, _, _])
{
    await SourceChecks.Interim(args);
    return;
}

if (args is ["--upload-trailers", _, _, _])
{
    await SourceChecks.SendTrailers(args);
    return;
}

if (args is ["--upload-echo", var targetPort])
{
    await SourceChecks.Echo(int.Parse(targetPort));
    return;
}

if (args is ["client"])
{
    await ClientChecks.Check();
    await DownloadChecks.Check();
    await HandoffProbe.Check();
    await ClientUploadChecks.Check();
    await LongReplyChecks.Check();
    await SourceChecks.Check();
    return;
}

if (args is ["waiting-client"])
{
    await WaitingClientChecks.Check();
    return;
}

if (args is ["read-publication"])
{
    await ReadPublicationChecks.Check();
    return;
}

if (args is ["exchange-schedule", ..])
{
    int schedules = args.Length > 1 ? int.Parse(args[1]) : 5000;
    try
    {
        Simulation.InterimScheduleChecks.Check(schedules);
        Simulation.DuplexScheduleChecks.Check(schedules);
        Simulation.SwitchScheduleChecks.Check(schedules);
    }
    catch (InvalidDataException error)
    {
        Console.Error.WriteLine(error.Message);
        Environment.ExitCode = 1;
    }
    return;
}

if (args is ["stream-schedule", ..])
{
    try { Simulation.StreamScheduleChecks.Check(args.Length > 1 ? int.Parse(args[1]) : 20000); }
    catch (InvalidDataException error)
    {
        Console.Error.WriteLine(error.Message);
        Environment.ExitCode = 1;
    }
    return;
}

if (args is ["accept-retry", ..])
{
    await AcceptRetryChecks.Check(args.Length > 1 ? args[1] : "all");
    return;
}

if (args is ["schedule", ..])
{
    try { Simulation.ScheduleChecks.Check(args.Length > 1 ? int.Parse(args[1]) : 20000); }
    catch (InvalidDataException error)
    {
        Console.Error.WriteLine(error.Message);
        Environment.ExitCode = 1;
    }
    return;
}

if (args is ["simulation", ..])
{
    try { Simulation.SimulationChecks.Check(args.Length > 1 ? int.Parse(args[1]) : 5000); }
    catch (InvalidDataException error)
    {
        Console.Error.WriteLine(error.Message);
        Environment.ExitCode = 1;
    }
    return;
}

if (args is ["request-deadline"])
{
    try { await RequestDeadlineChecks.Check(); }
    catch (InvalidDataException error)
    {
        Console.Error.WriteLine(error.Message);
        Environment.ExitCode = 1;
    }
    return;
}

if (args is ["response-deadline"])
{
    await ResponseDeadlineChecks.Check();
    return;
}

if (args is ["write-lifetime"])
{
    await WriteLifetime.Check();
    return;
}

if (args is ["body-blocks"])
{
    await BodyBlocksChecks.Check();
    return;
}

if (args is ["body-lifetime"])
{
    BodyLifetime.Check();
    return;
}

if (args is ["borrowed-prefix"])
{
    await AsyncResponseChecks.MeasurePrefixes();
    return;
}

if (args is ["async-response"])
{
    await AsyncResponseChecks.Check();
    return;
}

if (args is ["--upgrade-required", var requiredPort, var requiredProtocol, var requiredMode])
{
    await UpgradeRequired.Listen(int.Parse(requiredPort), requiredProtocol == "-" ? null : requiredProtocol, requiredMode == "streaming");
    return;
}

if (args is ["response-writer"])
{
    await ResponseWriterChecks.Check();
    return;
}

// The streaming benchmark can omit the deliberate scheduler handoff.
// Every transport operation is still awaited in either configuration.
bool yieldBetweenWrites = args is not [_, "--no-yield"];
var options = new ServerOptions { Port = int.Parse(args[0]), MaxRequests = 2, MaxBodyBytes = 3, MaxBufferedBodyBytes = 4 };
using var release = new SemaphoreSlim(0);
await HttpServer.ListenAsync(options, (request, _) =>
{
    if (request.Path == "/release")
    {
        release.Release();
        return ValueTask.FromResult(new HttpResponse(200));
    }
    var response = request.Path switch
    {
        var path when path.StartsWith("/tails/", StringComparison.Ordinal) => Tails(request),
        // /inject/n/0d puts byte 0x0d into a field name, /inject/v/0d into a value.
        var path when path.StartsWith("/inject/", StringComparison.Ordinal) && path.Length == 12 =>
            new HttpResponse(200) { Headers = { path[8] == 'n'
                ? new("X-In" + (char)Convert.ToInt32(path[10..], 16) + "ject", "x")
                : new("X-Injected", "a" + (char)Convert.ToInt32(path[10..], 16) + "b") } },
        var path when path.StartsWith("/name/", StringComparison.Ordinal) =>
            new HttpResponse(200) { Headers = { new(path[6..], "x") } },
        var path when path.StartsWith("/pair/", StringComparison.Ordinal) && path.Length == 15 =>
            new HttpResponse(200) { Headers = { new(new string('N', int.Parse(path[6..10])),
                                                   new string('v', int.Parse(path[11..]))) } },
        var path when path.StartsWith("/budget/", StringComparison.Ordinal) => Budget(request),
        "/hold" or "/hold-fail" when request.Body.Length == 3 => HttpResponse.Stream(async (body, token) =>
        {
            await body.WriteAsync(request.Body[..1]);
            await release.WaitAsync(token);
            if (request.Path == "/hold-fail") throw new IOException("Stopped after release");
            await body.WriteAsync(request.Body[1..]);
        }, request.Body.Length),
        "/stream" or "/stream/fail" or "/stream/fixed" or "/stream/empty" or "/stream/over"
            or "/stream/short" or "/stream/tail" or "/stream/tail-short" => StreamResponse(request.Path, yieldBetweenWrites),
        "/length" => new HttpResponse(200) { Headers = { new("CoNtEnT-LeNgTh", "3") } },
        "/coding" => new HttpResponse(200) { Headers = { new("Transfer-Encoding", "chunked") } },
        "/newline" => new HttpResponse(200) { Headers = { new("X-Test", "a\r\nb") } },
        "/throw" => throw new InvalidOperationException(),
        "/reset" => new HttpResponse(205),
        // What the handler was given (#134).
        "/authority" => new HttpResponse(200, System.Text.Encoding.ASCII.GetBytes(request.Authority)),
        "/host" => new HttpResponse(200, System.Text.Encoding.ASCII.GetBytes(
            string.Join(',', request.Headers.Where(field => field.Name == "host").Select(field => field.Value)))),
        "/ok" => new HttpResponse(200, request.Body) { Headers = { new("X-Test", "yes") } },
        _ => Planned(request.Path)
    };
    return ValueTask.FromResult(response);
});

static HttpResponse StreamResponse(string path, bool yieldBetweenWrites)
{
    int? length = path switch
    {
        "/stream/fixed" or "/stream/short" or "/stream/tail" or "/stream/tail-short" => 3,
        "/stream/over" => 2,
        _ => null
    };
    var response = HttpResponse.Stream(async (body, token) =>
    {
        if (path == "/stream/empty") { await body.WriteAsync(ReadOnlyMemory<byte>.Empty); return; }
        await body.WriteAsync(1, span => { span[0] = (byte)'a'; return 1; });
        if (yieldBetweenWrites) await Task.Yield();
        token.ThrowIfCancellationRequested();
        await body.WriteAsync(ReadOnlyMemory<byte>.Empty);
        if (path == "/stream/fail") throw new IOException("Stopped after the first write");
        if (path is "/stream/short" or "/stream/tail-short") return;
        if (path == "/stream/over")
        {
            try { await body.WriteAsync("bc"u8.ToArray()); } catch (InvalidOperationException) { }
            try { await body.WriteAsync("b"u8.ToArray()); } catch (InvalidOperationException) { }
            return;
        }
        await body.WriteAsync(2, span => { "\r\n"u8.CopyTo(span); return 2; });
    }, length);
    if (path is "/stream/tail" or "/stream/tail-short") response.Trailers.Add(new("X-End", "yes"));
    return response;
}

static HttpResponse Budget(HttpRequest request)
{
    int status = int.Parse(request.Path[8..]);
    var response = new HttpResponse(status, status == 200 ? "0123456789"u8.ToArray() : ReadOnlyMemory<byte>.Empty);
    foreach (var (name, value) in request.Headers)
    {
        if (!int.TryParse(value, out int n) || n < 0) continue;
        if (name == "x-count" && n <= 101)
            for (int i = 0; i < n; i++) response.Headers.Add(new("X-Pad", "x"));
        if (name == "x-pad" && n <= 8193)
            response.Headers.Add(new("X-Pad", new string('x', n)));
    }
    return response;
}

static HttpResponse Planned(string path)
{
    bool empty = path.StartsWith("/empty/", StringComparison.Ordinal);
    int status = int.Parse(empty ? path[7..] : path[1..]);
    return new HttpResponse(status, empty ? ReadOnlyMemory<byte>.Empty : "abc"u8.ToArray())
    {
        Headers = { new("X-Test", "planned") }
    };
}

static HttpResponse Tails(HttpRequest request)
{
    var response = new HttpResponse(int.Parse(request.Path[7..]));
    foreach (var (name, value) in request.Headers)
    {
        int.TryParse(value, out int n);
        switch (name)
        {
            case "x-body" when n is >= 0 and <= 65536:
                response = response with { Body = Enumerable.Repeat((byte)'b', n).ToArray() };
                break;
            case "x-headers" when n <= 101:
            case "x-tails" when n <= 101:
                var fields = name == "x-tails" ? response.Trailers : response.Headers;
                for (int i = 0; i < n; i++) fields.Add(new("X-Pad", "x"));
                break;
            case "x-width" when n is >= 0 and <= 8193:
                response.Trailers.Add(new("X-Pad", new string('x', n)));
                break;
            case "x-long" when n is >= 0 and <= 8193:
                response.Trailers.Add(new("X-" + new string('n', n), ""));
                break;
            case "x-char" when n is >= 0 and <= 255:
                response.Trailers.Add(new($"X-A{(char)n}B", "end"));
                break;
            case "x-invalid": response.Trailers.Add(new("X-Note", "a\r\nb")); break;
            case "x-field": response.Trailers.Add(new(value, "end")); break;
        }
    }
    return response;
}
