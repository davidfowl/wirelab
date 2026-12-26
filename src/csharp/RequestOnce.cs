using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

sealed partial class Wire
{
    public static bool RequestFields(uint extra, bool length) => extra <= (length ? 97u : 98u);

    [System.Runtime.CompilerServices.RuntimeAsyncMethodGeneration(false)]
    public static async Task<int> RequestOnce(string[] args)
    {
        if (args.Length is < 4 or > 200 || args.Length % 2 != 0) return 2;
        string authority = args[1], method = args[2], target = args[3];
        if (!ushort.TryParse(authority, out var port) || port == 0 || authority != port.ToString()) return 2;
        if (method is "" or "CONNECT" or "TRACE") return 2;
        foreach (char c in method) if (!Token(c)) return 2;
        if (!(target == "*" && method == "OPTIONS") && !(target.StartsWith('/') && Component(target, true))) return 2;
        var head = new StringBuilder($"{method} {target} HTTP/1.1");
        if (head.Length > Http11.Limits.LineBytes) return 2;
        head.Append($"\r\nHost: 127.0.0.1:{authority}\r\nConnection: close\r\n");
        for (int i = 4; i < args.Length; i += 2)
        {
            string name = args[i], value = args[i + 1];
            if (name.Length == 0 || name.Length + 2 + value.Length > Http11.Limits.LineBytes) return 2;
            foreach (char c in name) if (!Token(c)) return 2;
            if (name.ToLowerInvariant() is "host" or "connection" or "content-length" or "transfer-encoding"
                or "te" or "trailer" or "upgrade" or "expect" or "keep-alive" or "proxy-connection") return 2;
            foreach (char c in value) if (c != '\t' && (c < ' ' || c > '~')) return 2;
            head.Append($"{name}: {value}\r\n");
            if (head.Length > Http11.Limits.SectionBytes - 2) return 2;
        }
        using var source = Console.OpenStandardInput();
        using var body = new BodyBuffer();
        byte[] buf = new byte[Http11.Limits.ReadBufferBytes];
        int n;
        while ((n = await source.ReadAsync(buf)) != 0)
        {
            if (body.Length + n > Limit || method is "GET" or "HEAD" or "DELETE" or "OPTIONS") return 2;
            body.Append(buf.AsSpan(0, n));
        }
        bool length = body.Length > 0 || method is "POST" or "PUT" or "PATCH";
        if (!RequestFields((uint)((args.Length - 4) / 2), length)) return 2;
        if (length)
        {
            head.Append($"Content-Length: {body.Length}\r\n");
        }
        head.Append("\r\n");
        if (head.Length > Http11.Limits.SectionBytes) return 2;
        using var timeout = new CancellationTokenSource(FixtureOptions.ExchangeTimeout);
        using var socket = new TcpClient { NoDelay = true };
        await socket.ConnectAsync(IPAddress.Loopback, port, timeout.Token);
        using var wire = new Wire(socket.GetStream(), timeout.Token);
        await wire.Write(head.ToString());
        return await wire.Duplex(socket.Client, method, body, Console.OpenStandardOutput());
    }

    static void StopWriting(Socket socket)
    {
        try { socket.Shutdown(SocketShutdown.Send); }
        catch (SocketException) { } // The peer may already have closed.
    }

    [System.Runtime.CompilerServices.RuntimeAsyncMethodGeneration(false)]
    async Task<int> Duplex(Socket socket, string method, BodyBuffer body, Stream output)
    {
        using var stage = new BodyBuffer();
        var writer = transport.WriteAsync(body.Written, token);
        int final = 0;
        bool complete = false;
        try
        {
            for (int interim = 0; interim <= 16; interim++)
            {
                var (status, mode, size, _) = await Head(method == "HEAD");
                if (status < 200) continue;
                final = status;
                if (final >= 400) StopWriting(socket);
                await Pump(mode, size, stage, null);
                if (!MayPublish(status, stage.Length)) throw new InvalidDataException("Content on 205");
                complete = true;
                break;
            }
            if (final == 0) throw new InvalidDataException("Too many interim responses");
        }
        finally
        {
            if (!complete) StopWriting(socket);
            try { await writer; }
            catch (IOException) when (!complete || final >= 400) { }
        }
        await WriteSummaryAsync(output, token, stage.Length, final);
        await output.WriteAsync(stage.Written, token);
        return 0;
    }
}
