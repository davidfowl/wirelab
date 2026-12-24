using System.Net.Sockets;
using System.Text;
using Http11;

// The origin controls the cut. Only observe the public API, including a
// second call on the same instance when the first one failed.
static class EofProbe
{
    public static async Task Run(int port, string method, int count)
    {
        using var output = Console.OpenStandardOutput();
        for (int i = 0; i < count; i++)
        {
            using var socket = new TcpClient { NoDelay = true };
            await socket.ConnectAsync("127.0.0.1", port);
            await using var client = new ClientConnection(socket.GetStream(), $"127.0.0.1:{port}");
            await Attempt(client, new ClientRequest(method, "/1"), output);
            await Attempt(client, new ClientRequest("GET", "/2"), output);
        }
    }

    static async Task Attempt(ClientConnection client, ClientRequest request, Stream output)
    {
        ClientResponse response = null;
        string result;
        try
        {
            response = await client.SendAsync(request);
            result = $"{response.StatusCode} {response.Body.Length}";
        }
        catch (InvalidOperationException) { result = "refused"; }
        catch (Exception ex) when (ex is IOException or InvalidDataException or SocketException)
        {
            result = "failed";
        }
        string state = client.CanSend ? "ready" : "closed";
        await output.WriteAsync(Encoding.ASCII.GetBytes($"{result} {state}\n"));
        if (response != null) await output.WriteAsync(response.Body);
    }
}
