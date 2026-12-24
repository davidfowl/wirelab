using System.Net.Sockets;
using System.Text;
using Http11;

if (args.Length < 3 || !ushort.TryParse(args[0], out ushort port)) return 2;
using var socket = new TcpClient { NoDelay = true };
try
{
    await socket.ConnectAsync("127.0.0.1", port);
    await using var client = new ClientConnection(socket.GetStream(), $"127.0.0.1:{port}");
    using var output = Console.OpenStandardOutput();
    for (int i = 2; i < args.Length; i++)
    {
        bool sections = args[1] == "sections";
        string method = args[i];
        if (args[1] == "paths" && i + 1 == args.Length) return 2;
        string target = args[1] == "paths" ? args[++i] : $"/{i - 1}";
        var request = new ClientRequest(method, target, method == "POST" ? new byte[] { 97, 0, 255, 13, 10 } : default);
        if (sections)
        {
            request.Headers.Add(new("X-Test", "one"));
            request.Headers.Add(new("X-Test", "two"));
        }
        var response = await client.SendAsync(request);
        if (sections)
        {
            foreach (var fields in new[] { response.Headers, response.Trailers })
            {
                foreach (var field in fields)
                    await output.WriteAsync(Encoding.Latin1.GetBytes($"{field.Name}:{field.Value}\r\n"));
                await output.WriteAsync("\r\n"u8.ToArray());
            }
        }
        await output.WriteAsync(Encoding.ASCII.GetBytes($"{response.StatusCode} {response.Body.Length}\n"));
        await output.WriteAsync(response.Body);
    }
    return 0;
}
catch (Exception e) when (e is IOException or InvalidDataException or InvalidOperationException or SocketException or OperationCanceledException)
{
    return 1;
}
