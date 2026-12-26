// One connection through our client or HttpClient. See ../README.md for the protocol with run.py.
using System.Net.Sockets;
using Http11;

var (kind, port, name, warm, count) = (args[0], args[1], args[2], int.Parse(args[3]), int.Parse(args[4]));
int size = name switch { "large" => 65536, "trailer" => 48, _ => 13 };
bool post = name == "post";
string path = post ? "/small" : "/" + name;
byte[] body = "hello, origin"u8.ToArray();

Func<int, Task> run;
if (kind == "wirelab")
{
    var socket = new TcpClient { NoDelay = true };
    await socket.ConnectAsync("127.0.0.1", int.Parse(port));
    var client = new ClientConnection(socket.GetStream(), "127.0.0.1:" + port);
    run = async n =>
    {
        for (int i = 0; i < n; i++)
        {
            var reply = await client.SendAsync(post ? new("POST", path, body) : new("GET", path));
            Check(reply.StatusCode, reply.Body.Length, name != "trailer" || (reply.Trailers is [var sum] && sum.Name.Equals("X-Sum", StringComparison.OrdinalIgnoreCase) && sum.Value == "48"));
        }
    };
}
else
{
    var client = new HttpClient(new SocketsHttpHandler { MaxConnectionsPerServer = 1, UseProxy = false, UseCookies = false, AllowAutoRedirect = false });
    var uri = new Uri($"http://127.0.0.1:{port}{path}");
    run = async n =>
    {
        for (int i = 0; i < n; i++)
        {
            using var request = new HttpRequestMessage(post ? HttpMethod.Post : HttpMethod.Get, uri);
            if (post) request.Content = new ByteArrayContent(body);
            using var reply = await client.SendAsync(request);
            var data = await reply.Content.ReadAsByteArrayAsync();
            Check((int)reply.StatusCode, data.Length, name != "trailer" || reply.TrailingHeaders.GetValues("X-Sum").Single() == "48");
        }
    };
}
await run(warm);
Console.WriteLine("ready");
Console.ReadLine();
await run(count);
Console.WriteLine("done");
Console.ReadLine();

void Check(int status, int length, bool trailer)
{
    if (status != 200 || length != size || !trailer) throw new InvalidDataException($"bad reply {status} {length}");
}
