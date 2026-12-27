// Many callers on our pool or HttpClient. See ../README.md for the protocol with run.py.
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using Http11;

var (kind, port, connections, callers) = (args[0], int.Parse(args[1]), int.Parse(args[2]), int.Parse(args[3]));
var (warm, count) = (int.Parse(args[4]), int.Parse(args[5]));

Func<Task> send;
if (kind == "wirelab")
{
    var pool = new ClientPool("127.0.0.1:" + port, async cancellation =>
    {
        var socket = new Socket(SocketType.Stream, ProtocolType.Tcp) { NoDelay = true };
        await socket.ConnectAsync(IPAddress.Loopback, port, cancellation);
        return new NetworkStream(socket, ownsSocket: true);
    }, new() { MaxConnections = connections });
    send = async () =>
    {
        var reply = await pool.SendAsync(new("GET", "/small"));
        Check(reply.StatusCode, reply.Body.Length);
    };
}
else
{
    var client = new HttpClient(new SocketsHttpHandler { MaxConnectionsPerServer = connections, UseProxy = false, UseCookies = false, AllowAutoRedirect = false });
    var uri = new Uri($"http://127.0.0.1:{port}/small");
    send = async () =>
    {
        using var reply = await client.GetAsync(uri);
        Check((int)reply.StatusCode, (await reply.Content.ReadAsByteArrayAsync()).Length);
    };
}
await Run(warm);
Console.WriteLine("ready");
Console.ReadLine();
var took = await Run(count);
Console.WriteLine("done");
Console.ReadLine();
foreach (long ticks in took) Console.WriteLine((long)Stopwatch.GetElapsedTime(0, ticks).TotalNanoseconds);

async Task<long[]> Run(int n)
{
    var took = new long[n];
    int next = -1;
    await Task.WhenAll(Enumerable.Range(0, callers).Select(_ => Task.Run(async () =>
    {
        for (int i; (i = Interlocked.Increment(ref next)) < n;)
        {
            long start = Stopwatch.GetTimestamp();
            await send();
            took[i] = Stopwatch.GetTimestamp() - start;
        }
    })));
    return took;
}

static void Check(int status, int length)
{
    if (status != 200 || length != 13) throw new InvalidDataException($"bad reply {status} {length}");
}
