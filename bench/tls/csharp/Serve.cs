// rustls from C#, through the few functions in rustls.c, and the server that sockets.py measures.
using System.Net;
using System.Net.Security;
using System.Net.Sockets;
using System.Runtime.InteropServices;

static partial class Rust
{
    const string L = "wrustls";
    [LibraryImport(L)] public static partial nint w_client([MarshalAs(UnmanagedType.LPUTF8Str)] string roots);
    [LibraryImport(L)] public static partial nint w_server(ReadOnlySpan<byte> pem, nuint n, ReadOnlySpan<byte> key, nuint m, nuint tickets);
    [LibraryImport(L)] public static partial nint w_connect(nint config, [MarshalAs(UnmanagedType.LPUTF8Str)] string name);
    [LibraryImport(L)] public static partial nint w_accept(nint config);
    [LibraryImport(L)] public static partial long w_shake(nint c, ReadOnlySpan<byte> i, nuint n, Span<byte> o, nuint room, out int shaking);
    [LibraryImport(L)] public static partial long w_open(nint c, ReadOnlySpan<byte> i, nuint n, out nuint used, Span<byte> o, nuint room);
    [LibraryImport(L)] public static partial long w_seal(nint c, ReadOnlySpan<byte> i, nuint n, out nuint used, Span<byte> o, nuint room);
    [LibraryImport(L)] public static partial void w_free(nint c);
    public static nint Client(string folder) => Some(w_client($"{folder}/ca.pem"));
    public static nint Server(string folder, int tickets)
    {
        byte[] pem = File.ReadAllBytes($"{folder}/leaf.pem"), key = File.ReadAllBytes($"{folder}/leaf.key");
        return Some(w_server(pem, (nuint)pem.Length, key, (nuint)key.Length, (nuint)tickets));
    }
    public static nint Some(nint p) => p != 0 ? p : throw new Exception("rustls said no");
}

sealed class RustPair : Pair
{
    readonly nint client, server;
    readonly byte[] wire = scratch ??= new byte[1 << 17];
    [ThreadStatic] static byte[]? scratch;
    public RustPair(nint forClient, nint forServer)
    {
        client = Rust.Some(Rust.w_connect(forClient, "origin.test")); server = Rust.Some(Rust.w_accept(forServer));
        long n = Rust.w_shake(client, default, 0, wire, (nuint)wire.Length, out var a); int b = 1;
        for (var i = 0; i < 10 && (a | b) != 0; i++)
        {
            n = Rust.w_shake(server, wire.AsSpan(0, (int)n), (nuint)n, wire.AsSpan(1 << 16), 1 << 16, out b);
            n = Rust.w_shake(client, wire.AsSpan(1 << 16, (int)n), (nuint)n, wire, 1 << 16, out a);
        }
        if ((a | b) != 0) throw new Exception("no handshake");
    }
    void Move(nint from, nint to, Span<byte> data, Span<byte> into)
    {
        while (data.Length != 0)
        {
            var part = data[..Math.Min(data.Length, 65536)];
            var n = Rust.w_seal(from, part, (nuint)part.Length, out var used, wire, (nuint)wire.Length);
            data = data[(int)used..];
            for (var at = 0; at < n;)
            {
                var got = Rust.w_open(to, wire.AsSpan(at, (int)n - at), (nuint)(n - at), out var took, into, (nuint)into.Length);
                if (got <= 0 && took == 0) throw new Exception("stuck");
                into = into[(int)got..]; at += (int)took;
            }
            while (into.Length != 0 && data.Length == 0) { var got = Rust.w_open(to, default, 0, out _, into, (nuint)into.Length); if (got <= 0) throw new Exception("short"); into = into[(int)got..]; }
        }
    }
    public override void Exchange(byte[] request, byte[] buffer, int size)
    {
        Move(client, server, request, buffer.AsSpan(0, request.Length));
        Move(server, client, buffer.AsSpan(buffer.Length - size), buffer.AsSpan(0, size));
    }
    public override void Dispose() { Rust.w_free(client); Rust.w_free(server); }
}

/// <summary>One small server with four ways to do its bytes, so that the difference is the TLS.</summary>
static class Serve
{
    const int Request = 120;
    public static async Task Run(string kind, int size, SslServerAuthenticationOptions options, string folder)
    {
        using var listener = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp);
        listener.Bind(new IPEndPoint(IPAddress.Loopback, 0)); listener.Listen(1024);
        var reply = new byte[size]; reply.AsSpan().Fill((byte)'r');
        options.AllowTlsResume = true;
        var context = kind == "session" ? TlsContext.CreateServer(options) : null;
        var rust = kind == "rustls" ? Rust.Server(folder, 2) : 0;
        Console.WriteLine(((IPEndPoint)listener.LocalEndPoint!).Port);
        _ = Task.Run(() => { while (Console.ReadLine() is not null) Console.WriteLine($"{Environment.CpuUsage.TotalTime.TotalMicroseconds:f0} {GC.GetTotalAllocatedBytes()} {Environment.WorkingSet}"); Environment.Exit(0); });
        while (true)
        {
            var peer = await listener.AcceptAsync(); peer.NoDelay = true;
            _ = Task.Run(async () =>
            {
                try
                {
                    using (peer) await (kind switch
                    {
                        "clear" => Clear(peer, reply),
                        "stream" => Secure(new NetworkStream(peer), options, reply),
                        "session" => Session(peer, context!, reply),
                        "rustls" => Rusty(peer, rust, reply),
                        _ => throw new ArgumentException(kind),
                    });
                }
                catch (Exception e) when (e is IOException or SocketException) { }
                catch (Exception e) { Console.Error.WriteLine(e); }
            });
        }
    }
    static async Task Clear(Socket peer, byte[] reply)
    {
        var buffer = new byte[4096]; var have = 0;
        while (true)
        {
            var n = await peer.ReceiveAsync(buffer.AsMemory(have)); if (n == 0) return;
            for (have += n; have >= Request; have -= Request) await All(peer, reply);
        }
    }
    static async Task Secure(Stream below, SslServerAuthenticationOptions options, byte[] reply)
    {
        await using var tls = new SslStream(below);
        await tls.AuthenticateAsServerAsync(options);
        var buffer = new byte[4096]; var have = 0;
        while (true)
        {
            var n = await tls.ReadAsync(buffer.AsMemory(have)); if (n == 0) return;
            for (have += n; have >= Request; have -= Request) await tls.WriteAsync(reply);
        }
    }
    static async ValueTask All(Socket peer, ReadOnlyMemory<byte> data) { while (data.Length != 0) data = data[await peer.SendAsync(data)..]; }
    static async Task Session(Socket peer, TlsContext context, byte[] reply)
    {
        var outgoing = System.Buffers.ArrayPool<byte>.Shared.Rent(80_000);
        try { await Session(peer, context, reply, outgoing); } finally { System.Buffers.ArrayPool<byte>.Shared.Return(outgoing); }
    }
    static async Task Session(Socket peer, TlsContext context, byte[] reply, byte[] outgoing)
    {
        using var tls = new TlsBufferSession(); tls.SetContext(context);
        byte[] into = new byte[17000], plain = new byte[4096]; int start = 0, end = 0, have = 0;
        while (!tls.IsHandshakeComplete)
        {
            var n = await peer.ReceiveAsync(into.AsMemory(end)); if (n == 0) return; end += n;
            while (true)
            {
                var status = tls.Handshake(into.AsSpan(start, end - start), outgoing, out var consumed, out var written);
                start += consumed; if (written != 0) await All(peer, outgoing.AsMemory(0, written));
                if (status == TlsOperationStatus.NeedsCertificateValidation) { tls.AcceptWithDefaultValidation(); continue; }
                if (status == TlsOperationStatus.Complete || consumed + written == 0) break;
            }
            if (start == end) start = end = 0;
        }
        while (true)
        {
            while (true) // The handshake may have taken the first request in, so ask without input too.
            {
                tls.Read(into.AsSpan(start, end - start), plain.AsSpan(have), out var consumed, out var written);
                start += consumed; have += written; if (consumed + written == 0) break;
                for (; have >= Request; have -= Request)
                {
                    int at = 0, room = 0;
                    while (at < reply.Length) { tls.Write(reply.AsSpan(at), outgoing.AsSpan(room), out var c, out var w); at += c; room += w; if (c == 0) break; if (outgoing.Length - room < 17000) { await All(peer, outgoing.AsMemory(0, room)); room = 0; } }
                    await All(peer, outgoing.AsMemory(0, room));
                }
            }
            if (start == end) start = end = 0;
            var n = await peer.ReceiveAsync(into.AsMemory(end)); if (n == 0) return; end += n;
        }
    }
    static async Task Rusty(Socket peer, nint config, byte[] reply)
    {
        var tls = Rust.Some(Rust.w_accept(config));
        var outgoing = System.Buffers.ArrayPool<byte>.Shared.Rent(80_000);
        try
        {
            byte[] into = new byte[17000], plain = new byte[4096]; int have = 0;
            for (var shaking = 1; shaking != 0;)
            {
                var n = await peer.ReceiveAsync(into); if (n == 0) return;
                var w = Rust.w_shake(tls, into.AsSpan(0, n), (nuint)n, outgoing, (nuint)outgoing.Length, out shaking);
                if (w < 0) throw new IOException(); await All(peer, outgoing.AsMemory(0, (int)w));
            }
            int start = 0, end = 0;
            while (true)
            {
                do
                {
                    var got = Rust.w_open(tls, into.AsSpan(start, end - start), (nuint)(end - start), out var used, plain.AsSpan(have), (nuint)(plain.Length - have));
                    if (got < 0) throw new IOException(); start += (int)used; have += (int)got;
                    for (; have >= Request; have -= Request)
                        for (var at = 0; at < reply.Length;)
                        {
                            var w = Rust.w_seal(tls, reply.AsSpan(at, Math.Min(65536, reply.Length - at)), (nuint)Math.Min(65536, reply.Length - at), out var took, outgoing, (nuint)outgoing.Length);
                            at += (int)took; await All(peer, outgoing.AsMemory(0, (int)w));
                        }
                } while (start != end);
                start = 0; end = await peer.ReceiveAsync(into); if (end == 0) return;
            }
        }
        finally { Rust.w_free(tls); System.Buffers.ArrayPool<byte>.Shared.Return(outgoing); }
    }
}
