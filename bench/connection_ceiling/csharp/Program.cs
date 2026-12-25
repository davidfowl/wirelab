using Http11;

// Hold every exchange open once its request is complete. `/respond` first
// sends the largest response head, so its buffer is held as well.
int port = int.Parse(args[0]), connections = int.Parse(args[1]), entered = 0;
var hour = TimeSpan.FromHours(1);
var options = new ServerOptions
{
    Port = port, MaxConnections = connections, Backlog = 1024, MaxBodyBytes = args.Length > 2 ? int.Parse(args[2]) : 1,
    HeaderTimeout = hour, BodyTimeout = hour, HandlerTimeout = hour, WriteTimeout = hour
};
await HttpServer.ListenAsync(options, async (request, token) =>
{
    if (request.Path == "/entered") return HttpResponse.Text(Volatile.Read(ref entered).ToString());
    if (request.Path == "/collect")
    {
        GC.Collect(2, GCCollectionMode.Aggressive, true, true);
        return HttpResponse.Text(GC.GetTotalMemory(false).ToString());
    }
    if (request.Path == "/upload") return HttpResponse.Text(request.Body.Length.ToString());
    if (request.Path == "/large") return HttpResponse.Write(1 << 20, buffer => { buffer.Fill(98); return buffer.Length; });
    if (request.Path == "/respond")
    {
        var response = HttpResponse.Stream(async (body, stop) =>
        {
            await body.WriteAsync("a"u8.ToArray());
            Interlocked.Increment(ref entered);
            await Task.Delay(-1, stop);
            GC.KeepAlive(request);
        });
        for (int i = 0; i < 90; i++) response.Headers.Add(new("X-Pad", new string('r', 700)));
        return response;
    }
    Interlocked.Increment(ref entered);
    await Task.Delay(-1, token);
    GC.KeepAlive(request);
    return HttpResponse.Text("released");
});
