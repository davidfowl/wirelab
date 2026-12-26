using System.Net;
using System.Net.Sockets;
using Http11;

// One application task owns this session, including disposal. No pipelining.
sealed class GetSession(int port) : IAsyncDisposable
{
    TcpClient? tcp;
    ClientConnection? http;
    bool ended;
    public int Connections { get; private set; }
    public int IdleEnds { get; private set; }

    public async ValueTask<ClientResponse> GetAsync(string path, CancellationToken cancellation)
    {
        ObjectDisposedException.ThrowIf(ended, this);
        try
        {
            cancellation.ThrowIfCancellationRequested();
            if (http is not null)
            {
                if (!http.CanSend)
                    throw new IOException("The previous connection ended without a usable boundary.");
                if (await IdleEndAsync(tcp!.Client, cancellation))
                {
                    IdleEnds++;
                    await DisconnectAsync();
                }
            }
            if (http is null)
            {
                tcp = new TcpClient(AddressFamily.InterNetwork) { NoDelay = true };
                await tcp.ConnectAsync(IPAddress.Loopback, port, cancellation);
                http = new ClientConnection(tcp.GetStream(), $"127.0.0.1:{port}");
                Connections++;
            }

            // The only submission. The library checks the network stream again.
            // Even a failure before a response is visible must not loop back here.
            var reply = await http.SendAsync(new ClientRequest("GET", path), cancellation);
            if (!http.CanSend && http.RetirementError is null &&
                reply.Headers.Any(h => h.Name.Equals("Connection", StringComparison.OrdinalIgnoreCase)
                    && h.Value.Equals("close", StringComparison.OrdinalIgnoreCase)))
                await DisconnectAsync();
            return reply;
        }
        catch
        {
            await DisposeAsync();
            throw;
        }
    }

    static async ValueTask<bool> IdleEndAsync(Socket socket, CancellationToken cancellation)
    {
        // Poll also signals data and errors. Only a nonempty read returning
        // zero identifies EOF. Nothing else owns or reads this idle stream.
        if (!socket.Poll(0, SelectMode.SelectRead)) return false;
        int read = await socket.ReceiveAsync(new byte[1], SocketFlags.Peek, cancellation);
        if (read != 0) throw new InvalidDataException("Unrequested bytes between replies.");
        return true;
    }

    async ValueTask DisconnectAsync()
    {
        var previous = http;
        http = null;
        try
        {
            if (previous is not null) await previous.DisposeAsync();
        }
        finally
        {
            tcp?.Dispose();
            tcp = null;
        }
    }

    public ValueTask DisposeAsync()
    {
        ended = true;
        return DisconnectAsync();
    }
}
