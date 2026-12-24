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
        bool paths = args[1] is "paths" or "expect";
        bool expect = args[1] == "expect" && i == 2;
        string method = args[i];
        if (paths && i + 1 == args.Length) return 2;
        string target = paths ? args[++i] : $"/{i - 1}";
        byte[] body = method == "POST" ? [97, 0, 255, 13, 10] : [];
        if (args[1] == "duplex" && method == "POST")
        {
            body = new byte[8 * 1024 * 1024];
            for (int j = 0; j < body.Length; j++) body[j] = (byte)(j % 251);
        }
        var request = new ClientRequest(method, target, body) { ExpectContinue = expect };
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
        if (args[1] is "duplex" or "expect") Console.WriteLine(client.CanSend ? "ready" : "closed");
    }
    return 0;
}
catch (Exception e) when (e is IOException or InvalidDataException or InvalidOperationException or SocketException or OperationCanceledException)
{
    return 1;
}
