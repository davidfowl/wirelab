using Microsoft.AspNetCore.Server.Kestrel.Core;

// The soak's host on Kestrel. Usage: port workers budget. See ../README.md.
const int largest = 4 << 20;
var brief = TimeSpan.FromSeconds(2);
long budget = long.Parse(args[2]), free = budget;
var builder = WebApplication.CreateSlimBuilder();
builder.Logging.ClearProviders();
builder.Services.Configure<HostOptions>(options => options.ShutdownTimeout = brief);
builder.WebHost.ConfigureKestrel(options =>
{
    options.Listen(System.Net.IPAddress.Loopback, int.Parse(args[0]));
    options.AddServerHeader = false;
    options.Limits.MaxConcurrentConnections = int.Parse(args[1]);
    // Kestrel counts the framing of chunks as well.
    options.Limits.MaxRequestBodySize = largest + (64 << 10);
    // Kestrel looks once a second and adds a second (TimeoutControl.cs), so this ends within three.
    options.Limits.RequestHeadersTimeout = options.Limits.KeepAliveTimeout = brief / 2;
    // Kestrel has no deadline for a body or a reply. It asks for a rate, after a grace.
    options.Limits.MinRequestBodyDataRate = new MinDataRate(1024, brief);
    options.Limits.MinResponseDataRate = new MinDataRate(1024, brief);
});
var app = builder.Build();
app.Run(async context =>
{
    var request = context.Request;
    string path = request.Path.Value!;
    if (path == "/free") await Reply(200, Interlocked.Read(ref free).ToString());
    else if (path == "/settle")
    {
        GC.Collect(2, GCCollectionMode.Aggressive, true, true);
        await Reply(200, "");
    }
    else if (path == "/sum")
    {
        // Hold room for the whole body before the first read, which is what sends 100 Continue.
        long size = request.ContentLength ?? largest;
        if (Interlocked.Add(ref free, -size) < 0)
        {
            Interlocked.Add(ref free, size);
            await Reply(503, "");
            return;
        }
        try
        {
            var body = new MemoryStream((int)(request.ContentLength ?? 0));
            await request.Body.CopyToAsync(body);
            uint sum = 0;
            foreach (byte b in body.GetBuffer().AsSpan(0, (int)body.Length)) sum = sum * 31 + b;
            await Reply(200, $"{body.Length} {sum}");
        }
        finally { Interlocked.Add(ref free, size); }
    }
    else if (path.StartsWith("/bytes/") && int.TryParse(path.AsSpan(7), out int size))
    {
        context.Response.ContentLength = size;
        for (int at = 0; at < size;)
        {
            int take = Math.Min(16384, size - at);
            Fill(context.Response.BodyWriter.GetSpan(take)[..take], at);
            context.Response.BodyWriter.Advance(take);
            if ((await context.Response.BodyWriter.FlushAsync(context.RequestAborted)).IsCompleted) return;
            at += take;
        }
    }
    else await Reply(200, request.QueryString.Value ?? "");

    async Task Reply(int status, string text)
    {
        context.Response.StatusCode = status;
        context.Response.ContentLength = text.Length;
        await context.Response.WriteAsync(text);
    }
});
await app.StartAsync();
await Task.Run(() => Console.In.ReadToEnd());
await app.StopAsync();
Console.WriteLine("stopped");

static void Fill(Span<byte> span, int start)
{
    for (int i = 0; i < span.Length; i++) span[i] = (byte)((start + i) % 251);
}
