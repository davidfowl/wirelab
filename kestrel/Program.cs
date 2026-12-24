using Microsoft.AspNetCore.Connections.Features;
using Microsoft.AspNetCore.Http.Features;
using System.Net;
using Microsoft.AspNetCore.Server.Kestrel.Core;

if (args is ["download"] or ["exchange", ..]) {
    try { await Exchange.Run(args[0] == "download" ? ["GET"] : args[1..], args[0] == "download"); }
    catch (Exception ex) when (ex is HttpRequestException or IOException or OperationCanceledException or InvalidDataException) {
        Console.Error.WriteLine(ex.Message);
        Environment.ExitCode = 1;
    }
    return;
}

if (args is ["test-decoder"]) { LengthEncodingChecks.Run(); return; }

if (args is ["digit-cil"]) {
    var method = typeof(LengthEncoding).GetMethod(nameof(LengthEncoding.IsDigit))!;
    var body = method.GetMethodBody()!;
    if (!method.IsStatic || method.ReturnType != typeof(bool) ||
        body.ExceptionHandlingClauses.Count != 0 ||
        !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(byte) }))
        throw new InvalidDataException("Unexpected digit metadata");
    Console.WriteLine(Convert.ToHexString(body.GetILAsByteArray()!));
    return;
}

if (args is ["decimal-cil"]) {
    var method = typeof(DecimalLength).GetMethod(nameof(DecimalLength.Append))!;
    var body = method.GetMethodBody()!;
    if (!method.IsStatic || method.ReturnType != typeof(uint) ||
        body.ExceptionHandlingClauses.Count != 0 ||
        !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(uint), typeof(uint) }))
        throw new InvalidDataException("Unexpected decimal metadata");
    Console.WriteLine(Convert.ToHexString(body.GetILAsByteArray()!));
    return;
}

if (args is ["coding-cil"]) {
    var method = typeof(CodingTable).GetMethod(nameof(CodingTable.Step))!;
    var field = typeof(CodingTable).GetField("Cells",
        System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static)!;
    if (method.Module != field.Module || !field.IsInitOnly || !method.IsStatic ||
        method.ReturnType != typeof(int) || field.FieldType != typeof(int[]) ||
        method.GetMethodBody()!.ExceptionHandlingClauses.Count != 0 ||
        !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(int), typeof(int) }))
        throw new InvalidDataException("Unexpected transition metadata");
    Console.WriteLine(Convert.ToHexString(method.GetMethodBody()!.GetILAsByteArray()!));
    Console.WriteLine(Convert.ToHexString(BitConverter.GetBytes(field.MetadataToken)));
    Console.WriteLine(string.Join(",", (int[])field.GetValue(null)!));
    return;
}

if (args is ["quota-cil"]) {
    foreach (var name in new[] { nameof(Quota.Admit), nameof(Quota.AllowReuse), nameof(Quota.Debit) }) {
        var method = typeof(Quota).GetMethod(name)!;
        var body = method.GetMethodBody()!;
        if (!method.IsStatic || method.IsGenericMethod || body.ExceptionHandlingClauses.Count != 0 ||
            method.ReturnType != (name == nameof(Quota.Debit) ? typeof(uint) : typeof(bool)) ||
            !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(uint) }))
            throw new InvalidDataException("Unexpected quota metadata");
        Console.WriteLine(name + " " + Convert.ToHexString(body.GetILAsByteArray()!));
    }
    return;
}

if (args is ["cil"]) {
    var method = typeof(Policy).GetMethod(nameof(Policy.Select))!;
    var bytes = method.GetMethodBody()!.GetILAsByteArray()!;
    var field = typeof(Policy).GetField("Table",
        System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static)!;
    if (method.Module != field.Module || !field.IsInitOnly || !method.IsStatic ||
        method.ReturnType != typeof(Mode) ||
        !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(Role), typeof(Transfer), typeof(Length) }))
        throw new InvalidDataException("Unexpected selector metadata");
    if (!BitConverter.IsLittleEndian) throw new PlatformNotSupportedException();
    var table = (Mode[])field.GetValue(null)!;
    Console.WriteLine(Convert.ToHexString(bytes));
    Console.WriteLine(Convert.ToHexString(BitConverter.GetBytes(field.MetadataToken)));
    Console.WriteLine(string.Join(",", table.Select(x => (int)x)));
    foreach (var type in new[] {typeof(Role), typeof(Transfer), typeof(Length), typeof(Mode)})
    {
        var values = Enum.GetValues(type).Cast<object>().Select(Convert.ToInt32);
        if (Enum.GetUnderlyingType(type) != typeof(int) || !values.SequenceEqual(Enumerable.Range(0, Enum.GetNames(type).Length)))
            throw new InvalidDataException("Non-contiguous policy enum");
        Console.WriteLine(string.Join(",", Enum.GetNames(type)));
    }
    return;
}

if (args is ["policy"]) {
    foreach (Role role in Enum.GetValues<Role>())
        foreach (Transfer te in Enum.GetValues<Transfer>())
            foreach (Length cl in Enum.GetValues<Length>())
                Console.WriteLine(Policy.Select(role, te, cl));
    return;
}

if (args is ["probe", var port]) {
    using var handler = new SocketsHttpHandler { AllowAutoRedirect = false, UseProxy = false };
    using var client = new HttpClient(handler) {
        BaseAddress = new Uri($"http://127.0.0.1:{int.Parse(port)}/"),
        DefaultRequestVersion = HttpVersion.Version11,
        DefaultVersionPolicy = HttpVersionPolicy.RequestVersionExact,
        Timeout = TimeSpan.FromSeconds(10)
    };
    foreach (var chunked in new[] { false, true }) {
        byte[] bytes = Enumerable.Range(0, 65537).Select(i => (byte)i).ToArray();
        using var message = new HttpRequestMessage(HttpMethod.Post, "echo?mode=binary") {
            Version = HttpVersion.Version11,
            VersionPolicy = HttpVersionPolicy.RequestVersionExact,
            Content = new ByteArrayContent(bytes)
        };
        message.Headers.TransferEncodingChunked = chunked;
        using var response = await client.SendAsync(message, HttpCompletionOption.ResponseHeadersRead);
        response.EnsureSuccessStatusCode();
        var received = await response.Content.ReadAsByteArrayAsync();
        if (response.Version != HttpVersion.Version11 ||
            !bytes.SequenceEqual(received))
            throw new InvalidDataException("HTTP/1.1 echo mismatch");
    }
    Console.WriteLine($"Port {port} passed fixed and chunked HTTP/1.1 binary requests");
    return;
}

var builder = WebApplication.CreateBuilder(args);
builder.WebHost.ConfigureKestrel(o => {
    o.AddServerHeader = false;
    o.RequestHeaderEncodingSelector = name =>
        name.Equals("Content-Length", StringComparison.OrdinalIgnoreCase)
            ? LengthEncoding.Instance : null;
    // RFC 9112 section 3.2.2. Route absolute-form by the URI authority.
    o.AllowHostHeaderOverride = true;
    o.Limits.MaxRequestBodySize = DecimalLength.Limit;
    o.Listen(IPAddress.Loopback, 18090, l => l.Protocols = HttpProtocols.Http1);
});
var app = builder.Build();
var countKey = new object();
app.Use(async (context, next) => {
    if (context.Request.Protocol != "HTTP/1.1") {
        context.Response.StatusCode = 505;
        context.Response.Headers.Connection = "close";
        return;
    }
    // Post-parse consistency check. Kestrel owns raw field parsing.
    var request = context.Request;
    var (coding, unsupported) = Codings.Classify(request.Headers.TransferEncoding);
    var length = request.ContentLength.HasValue ? Length.Valid : Length.Absent;
    if (Policy.Select(Role.Request, coding, length) == Mode.Reject) {
        context.Response.StatusCode = 400;
        context.Response.Headers.Connection = "close";
        return;
    }
    int lengthError = DecimalLength.Validate(request.Headers["Content-Length"], request.ContentLength);
    if (lengthError != 0) {
        context.Response.StatusCode = lengthError;
        context.Response.Headers.Connection = "close";
        return;
    }
    if (unsupported) {
        context.Response.StatusCode = 501;
        context.Response.Headers.Connection = "close";
        return;
    }
    var items = context.Features.GetRequiredFeature<IConnectionItemsFeature>().Items;
    uint used = items.TryGetValue(countKey, out var prior) ? (uint)prior! : 0u;
    if (!Quota.AllowReuse(used)) context.Response.Headers.Connection = "close";
    if (!Quota.Admit(used)) { context.Response.StatusCode = 503; return; }
    items[countKey] = Quota.Debit(used);
    if (HttpMethods.IsOptions(request.Method) &&
        context.Features.GetRequiredFeature<IHttpRequestFeature>().RawTarget == "*") {
        context.Response.StatusCode = StatusCodes.Status204NoContent;
        context.Response.Headers.Allow = "GET, HEAD, POST, OPTIONS";
        return;
    }
    await next(context);
});
app.MapGet("/authority", (HttpContext ctx) => Results.Text(ctx.Request.Host.Value));
app.MapMethods("/health", new[] { "HEAD", "GET" }, () => Results.Text("ok\n"));
app.MapPost("/echo", async (HttpContext ctx) => {
    // Drain and validate the request before committing a success response.
    ctx.Request.EnableBuffering(65536, 16 * 1024 * 1024);
    await ctx.Request.Body.CopyToAsync(Stream.Null, ctx.RequestAborted);
    ctx.Request.Body.Position = 0;
    ctx.Response.ContentLength = ctx.Request.Body.Length;
    ctx.Response.ContentType = "application/octet-stream";
    await ctx.Request.Body.CopyToAsync(ctx.Response.Body, ctx.RequestAborted);
});
app.MapGet("/status/204", () => Results.StatusCode(204));
app.MapGet("/status/304", () => Results.StatusCode(304));
// A committed response only gets its last chunk after clean request EOF.
// Flush each block before reading again so a slow peer bounds output.
app.MapPost("/stream", async (HttpContext ctx) => {
    var block = new byte[8192];
    ctx.Response.ContentType = "application/octet-stream";
    try {
        while (true) {
            int n = await ctx.Request.Body.ReadAsync(block, ctx.RequestAborted);
            if (n == 0) break;
            await ctx.Response.Body.WriteAsync(block.AsMemory(0, n), ctx.RequestAborted);
            await ctx.Response.Body.FlushAsync(ctx.RequestAborted);
        }
        if (!ctx.Response.HasStarted) await ctx.Response.StartAsync(ctx.RequestAborted);
    }
    catch (IOException) when (ctx.Response.HasStarted) { ctx.Abort(); }
    catch (OperationCanceledException) when (ctx.Response.HasStarted) { ctx.Abort(); }
});
app.MapGet("/stream", async (HttpContext ctx) => {
    ctx.Response.ContentType = "application/octet-stream";
    foreach (var block in new[] { "first", "", "second" }) {
        await ctx.Response.WriteAsync(block, ctx.RequestAborted);
        await ctx.Response.Body.FlushAsync(ctx.RequestAborted);
    }
});
// A private loopback protocol for checking that buffered bytes survive 101.
app.MapGet("/handoff", async (HttpContext ctx) => {
    var upgrade = ctx.Features.Get<IHttpUpgradeFeature>();
    if (upgrade?.IsUpgradableRequest != true ||
        ctx.Request.Headers.Upgrade.ToString() != "fixture/1") {
        ctx.Response.StatusCode = 400;
        return;
    }
    ctx.Response.Headers.Upgrade = "fixture/1";
    using var deadline = CancellationTokenSource.CreateLinkedTokenSource(ctx.RequestAborted);
    deadline.CancelAfter(TimeSpan.FromSeconds(5));
    await using var pipe = await upgrade.UpgradeAsync();
    var block = new byte[8192];
    try {
        while (true) {
            int n = await pipe.ReadAsync(block, deadline.Token);
            if (n == 0) return;
            await pipe.WriteAsync(block.AsMemory(0,n), deadline.Token);
            await pipe.FlushAsync(deadline.Token);
        }
    } catch (OperationCanceledException) when (deadline.IsCancellationRequested) {
        ctx.Abort();
    }
});
await app.RunAsync();
