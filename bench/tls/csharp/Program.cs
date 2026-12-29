// What TLS costs in .NET: CPU for a handshake, a request and a large reply, and memory for
// an idle connection. Both ends run on one thread and pass bytes through memory.
using System.Net.Security;
using System.Runtime.InteropServices;
using System.Security.Authentication;
using System.Security.Cryptography.X509Certificates;

var folder = args[1];
var root = X509CertificateLoader.LoadCertificateFromFile($"{folder}/ca.pem");
using var pem = X509Certificate2.CreateFromPemFile($"{folder}/leaf.pem", $"{folder}/leaf.key");
var policy = new X509ChainPolicy { TrustMode = X509ChainTrustMode.CustomRootTrust, RevocationMode = X509RevocationMode.NoCheck, DisableCertificateDownloads = true };
policy.CustomTrustStore.Add(root);
SslClientAuthenticationOptions Client(bool resume) => new() { TargetHost = "origin.test", EnabledSslProtocols = SslProtocols.Tls13, CertificateChainPolicy = policy, AllowTlsResume = resume };
var certificate = SslStreamCertificateContext.Create(pem, null, offline: true);
SslServerAuthenticationOptions Server(bool resume) => new() { ServerCertificateContext = certificate, EnabledSslProtocols = SslProtocols.Tls13, AllowTlsResume = resume };

if (args[0] == "serve") { await Serve.Run(args[2], int.Parse(args[3]), Server(true), folder); return; }
if (args[0] == "ending")
{
    foreach (var clean in new[] { true, false })
    {
        using var pair = new StreamPair(Client(false), Server(false));
        var small = new byte[4];
        pair.Exchange(new byte[4], new byte[8], 4);
        Console.WriteLine($"SslStream, {(clean ? "close message" : "cut")}: {pair.End(clean)}");
        using var sessions = new SessionPair(TlsContext.CreateClient(Client(false)), TlsContext.CreateServer(Server(false)));
        sessions.Exchange(new byte[4], new byte[8], 4);
        Console.WriteLine($"TlsBufferSession, {(clean ? "close message" : "cut")}: {sessions.End(clean)}");
    }
    return;
}
var results = new List<double>();
var buffer = new byte[1 << 20];
var request = new byte[120];
foreach (var resume in new[] { false, true })
{
    var make = Maker(resume);
    var spent = new List<double>();
    for (var round = 0; round < 1500; round++)
    {
        var start = Native.Cpu();
        using var pair = make();
        var time = Native.Cpu() - start;
        pair.Exchange(request, buffer, 150);
        if (round >= 1000) spent.Add(time);
    }
    results.Add(Median(spent));
}
{
    using var pair = Maker(false)();
    foreach (var (size, count) in new[] { (150, 2000), (65536, 200) })
    {
        var spent = new List<double>();
        for (var round = 0; round < 41; round++)
        {
            var start = Native.Cpu();
            for (var i = 0; i < count; i++) pair.Exchange(request, buffer, size);
            if (round >= 20) spent.Add((Native.Cpu() - start) / count);
        }
        results.Add(Median(spent));
    }
}
{
    const int Count = 500;
    var make = Maker(false);
    var pairs = new List<Pair>(Count);
    var before = Native.Held();
    for (var i = 0; i < Count; i++) { pairs.Add(make()); pairs[^1].Exchange(request, buffer, 150); }
    results.Add((Native.Held() - before) / Count / 1024);
    foreach (var pair in pairs) pair.Dispose();
}
Console.WriteLine($"{args[0]},{SafeOpenSsl()}," + string.Join(",", results.Select(v => v.ToString("f1"))));

static string SafeOpenSsl()
{
    var version = System.Security.Cryptography.SafeEvpPKeyHandle.OpenSslVersion;
    return $"OpenSSL {version >> 28}.{(version >> 20) & 0xff}.{(version >> 4) & 0xff}";
}
static double Median(List<double> values) { values.Sort(); return values[values.Count / 2]; }

Func<Pair> Maker(bool resume)
{
    if (args[0] == "SslStream") return () => new StreamPair(Client(resume), Server(resume));
    if (args[0] == "SslStream, server context kept") return () => new StreamPair(Client(resume), Server(true));
    if (args[0] == "SslStream, read after write") return () => new StreamPair(Client(resume), Server(true)) { Sync = true };
    if (args[0] == "rustls from C#") { var (a, b) = (Rust.Client(folder), Rust.Server(folder, 0)); return () => new RustPair(a, b); }
    var client = TlsContext.CreateClient(Client(resume));
    var server = TlsContext.CreateServer(Server(resume));
    return () => new SessionPair(client, server);
}

abstract class Pair : IDisposable
{
    public abstract void Exchange(byte[] request, byte[] buffer, int size);
    public abstract void Dispose();
}

/// <summary>A stream whose reads wait for the other end's writes.</summary>
sealed class Half : Stream
{
    readonly ArrayBufferWriter waiting = new();
    TaskCompletionSource<int>? reader;
    Memory<byte> target;
    public Half Other = null!;
    public override ValueTask<int> ReadAsync(Memory<byte> into, CancellationToken token = default)
    {
        if (into.Length == 0 && waiting.Length != 0) return new(0);
        if (waiting.Length != 0) return new(waiting.Take(into.Span));
        if (cut) { SawEnd = true; return new(0); }
        target = into;
        reader = new();
        return new(reader.Task);
    }
    public override ValueTask WriteAsync(ReadOnlyMemory<byte> data, CancellationToken token = default)
    {
        Other.waiting.Add(data.Span);
        if (Other.reader is { } it) { Other.reader = null; it.SetResult(Other.target.Length == 0 ? 0 : Other.waiting.Take(Other.target.Span)); }
        return default;
    }
    /// <summary>The transport has told SslStream that it ended.</summary>
    public bool SawEnd;
    bool cut;
    public void Cut() { cut = true; if (reader is { } it) { reader = null; SawEnd = true; it.SetResult(0); } }
    public override Task FlushAsync(CancellationToken token) => Task.CompletedTask;
    public override void Flush() { }
    public override int Read(byte[] buffer, int offset, int count) => throw new NotSupportedException();
    public override void Write(byte[] buffer, int offset, int count) => WriteAsync(buffer.AsMemory(offset, count));
    public override bool CanRead => true;
    public override bool CanWrite => true;
    public override bool CanSeek => false;
    public override long Length => throw new NotSupportedException();
    public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
    public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
    public override void SetLength(long value) => throw new NotSupportedException();
}

/// <summary>Bytes in order. It lets go of its memory when it is empty.</summary>
sealed class ArrayBufferWriter
{
    byte[] data = [];
    int start, end;
    public int Length => end - start;
    public ReadOnlySpan<byte> Span => data.AsSpan(start, Length);
    public void Add(ReadOnlySpan<byte> more)
    {
        if (data.Length - end < more.Length)
        {
            var bigger = new byte[Math.Max(4096, (Length + more.Length) * 2)];
            Span.CopyTo(bigger);
            (data, start, end) = (bigger, 0, Length);
        }
        more.CopyTo(data.AsSpan(end));
        end += more.Length;
    }
    public int Take(Span<byte> into)
    {
        var count = Math.Min(into.Length, Length);
        Span[..count].CopyTo(into);
        Skip(count);
        return count;
    }
    public void Skip(int count) { start += count; if (start == end) { start = end = 0; if (data.Length < 100_000 && !Keep) data = []; } }
    public bool Keep;
}

sealed class StreamPair : Pair
{
    readonly SslStream client, server;
    readonly Half theirs;
    public StreamPair(SslClientAuthenticationOptions forClient, SslServerAuthenticationOptions forServer)
    {
        Half up = new(), down = new();
        (up.Other, down.Other) = (down, up);
        (client, server) = (new(up), new(down));
        theirs = up;
        var accepting = server.AuthenticateAsServerAsync(forServer);
        client.AuthenticateAsClientAsync(forClient).GetAwaiter().GetResult();
        accepting.GetAwaiter().GetResult();
    }
    /// <summary>What the client reads when the server ends.</summary>
    public string End(bool clean)
    {
        var read = client.ReadAsync(new byte[4]).AsTask();
        if (clean) server.ShutdownAsync().GetAwaiter().GetResult();
        theirs.Cut(); // The transport ends either way, as with TCP.
        ended = true;
        try { return read.GetAwaiter().GetResult() == 0 ? theirs.SawEnd ? "end, after the transport ended" : "end, while the transport was open" : "bytes"; }
        catch (Exception error) { return "error: " + error.Message; }
    }
    static async Task Read(SslStream from, Memory<byte> into) => await from.ReadExactlyAsync(into);
    /// <summary>Write first and read then, so that no read has to wait.</summary>
    public bool Sync;
    static void Fill(SslStream from, Memory<byte> into) { while (into.Length != 0) { var t = from.ReadAsync(into); if (!t.IsCompleted) throw new Exception("not there"); into = into[t.GetAwaiter().GetResult()..]; } }
    public override void Exchange(byte[] request, byte[] buffer, int size)
    {
        if (Sync)
        {
            client.WriteAsync(request).GetAwaiter().GetResult(); Fill(server, buffer.AsMemory(0, request.Length));
            server.WriteAsync(buffer.AsMemory(buffer.Length - size)).GetAwaiter().GetResult(); Fill(client, buffer.AsMemory(0, size));
            return;
        }
        var got = Read(server, buffer.AsMemory(0, request.Length));
        client.WriteAsync(request).AsTask().GetAwaiter().GetResult();
        got.GetAwaiter().GetResult();
        got = Read(client, buffer.AsMemory(0, size));
        server.WriteAsync(buffer.AsMemory(buffer.Length - size)).AsTask().GetAwaiter().GetResult();
        got.GetAwaiter().GetResult();
    }
    bool ended;
    public override void Dispose()
    {
        if (ended) return;
        client.ShutdownAsync().GetAwaiter().GetResult();
        server.ShutdownAsync().GetAwaiter().GetResult();
        client.Dispose();
        server.Dispose();
    }
}

sealed class SessionPair : Pair
{
    [ThreadStatic] static byte[]? scratch;
    readonly TlsBufferSession client = new(), server = new();
    readonly ArrayBufferWriter up = new(), down = new();
    public SessionPair(TlsContext forClient, TlsContext forServer)
    {
        scratch ??= new byte[1 << 17];
        client.SetContext(forClient);
        server.SetContext(forServer);
        for (var i = 0; i < 10 && !(client.IsHandshakeComplete && server.IsHandshakeComplete); i++)
        {
            Shake(client, down, up);
            Shake(server, up, down);
        }
        if (!client.IsHandshakeComplete || !server.IsHandshakeComplete) throw new InvalidOperationException("no handshake");
    }
    public string End(bool clean)
    {
        var written = 0;
        if (clean) server.Shutdown(scratch, out written);
        return client.Read(scratch.AsSpan(0, written), new byte[4], out _, out _).ToString();
    }
    static void Shake(TlsBufferSession session, ArrayBufferWriter from, ArrayBufferWriter to)
    {
        while (true)
        {
            var status = session.Handshake(from.Span, scratch, out var consumed, out var written);
            from.Skip(consumed);
            to.Add(scratch.AsSpan(0, written));
            if (status == TlsOperationStatus.NeedsCertificateValidation)
            {
                if (session.AcceptWithDefaultValidation() != SslPolicyErrors.None) throw new AuthenticationException();
            }
            else if (status == TlsOperationStatus.Complete || status == TlsOperationStatus.NeedMoreData && consumed + written == 0) return;
        }
    }
    static void Move(TlsBufferSession from, TlsBufferSession to, ArrayBufferWriter way, ReadOnlySpan<byte> data, Span<byte> into)
    {
        while (data.Length != 0)
        {
            from.Write(data, scratch, out var consumed, out var written);
            data = data[consumed..];
            way.Add(scratch.AsSpan(0, written));
        }
        while (into.Length != 0)
        {
            var status = to.Read(way.Span, into, out var consumed, out var written);
            way.Skip(consumed);
            into = into[written..];
            if (consumed + written == 0) throw new InvalidOperationException(status.ToString());
        }
    }
    public override void Exchange(byte[] request, byte[] buffer, int size)
    {
        up.Keep = down.Keep = true;
        Move(client, server, up, request, buffer.AsSpan(0, request.Length));
        Move(server, client, down, buffer.AsSpan(buffer.Length - size), buffer.AsSpan(0, size));
        up.Keep = down.Keep = false;
        up.Skip(0);
        down.Skip(0);
    }
    public override void Dispose()
    {
        client.Shutdown(scratch, out _);
        server.Shutdown(scratch, out _);
        client.Dispose();
        server.Dispose();
    }
}

static partial class Native
{
    [StructLayout(LayoutKind.Sequential)] struct Time { public long Seconds, Nanoseconds; }
    [StructLayout(LayoutKind.Sequential)] struct Info { public nuint Arena, Free, Fast, Mapped, MappedBytes, Peak, FastBytes, Used, FreeBytes, Top; }
    [DllImport("libc")] static extern int clock_gettime(int clock, out Time time);
    [DllImport("libc")] static extern Info mallinfo2();
    public static double Cpu() { clock_gettime(3, out var time); return time.Seconds * 1e6 + time.Nanoseconds / 1e3; }
    /// <summary>Managed and native bytes in use. The native count is of the main arena only, so run with MALLOC_ARENA_MAX=1.</summary>
    public static double Held()
    {
        for (var i = 0; i < 3; i++) { GC.Collect(); GC.WaitForPendingFinalizers(); }
        var info = mallinfo2();
        return GC.GetTotalMemory(true) + (double)(info.Used + info.MappedBytes);
    }
}
