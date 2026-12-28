using System.Net.Sockets;
using System.Text;
using Http11;

// One handshake for tests/library/client_handshake.py. It reports what the caller sees.
static class HandshakeProbe
{
    static void Print(Stream output, IReadOnlyList<HttpField> fields)
    {
        foreach (var (name, value) in fields) output.Write(Encoding.Latin1.GetBytes($"{name}:{value}\n"));
        output.Write("\n"u8);
    }

    public static async Task<int> Run(string[] args)
    {
        using var socket = new TcpClient();
        await socket.ConnectAsync("127.0.0.1", int.Parse(args[1]));
        await using var client = new ClientConnection(socket.GetStream(), "origin.test",
            new() { ExchangeTimeout = TimeSpan.FromMilliseconds(int.Parse(args[2])) });
        var request = args[3] == "connect" ? ClientHandshake.Tunnel(args[4]) : ClientHandshake.Upgrade(args[4], args[5]);
        for (int i = 6; i < args.Length; i += 2) request.Headers.Add(new(args[i], args[i + 1]));
        using var output = Console.OpenStandardOutput();
        ClientHandshakeResult result;
        try { result = await client.HandshakeAsync(request); }
        catch (InvalidDataException) when (client.CanSend)
        {
            var reply = await client.SendAsync(new("GET", "/after"));
            output.Write(Encoding.ASCII.GetBytes($"invalid then {reply.StatusCode}\n"));
            return 0;
        }
        catch (Exception error) when (error is IOException or InvalidDataException or OperationCanceledException) { return 1; }
        if (client.CanSend) throw new Exception("The connection must end here");
        if (result.Refusal is { } refusal)
        {
            output.Write(Encoding.ASCII.GetBytes($"refused {refusal.StatusCode}\n"));
            Print(output, refusal.Headers);
            Print(output, refusal.Trailers);
            output.Write(refusal.Body.Span);
            return 0;
        }
        await using var channel = result.Handoff!;
        output.Write(Encoding.ASCII.GetBytes($"switched {channel.StatusCode}\n"));
        Print(output, channel.Headers);
        await channel.Stream.WriteAsync("ping"u8.ToArray());
        byte[] answer = new byte[4];
        await channel.Stream.ReadExactlyAsync(answer);
        output.Write(answer);
        return 0;
    }
}
