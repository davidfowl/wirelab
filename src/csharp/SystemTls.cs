using System;
using System.IO;
using System.Linq;
using System.Net.Security;
using System.Net.Sockets;
using System.Security.Authentication;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

/// <summary>The policy of spec/TLS.md for SslStream, for a machine that cannot load our library.</summary>
sealed class SystemTls
{
    const string ForServers = "1.3.6.1.5.5.7.3.1";
    static readonly CipherSuitesPolicy? Suites = MakeSuites();
    readonly X509Certificate2Collection? roots;

    internal SystemTls(string? host, string? pem)
    {
        if (host != null && Uri.CheckHostName(host) == UriHostNameType.Unknown)
            throw new ClientTlsException("TLS cannot start: the host is not a name or an address");
        if (pem == null) return;
        roots = [];
        try { roots.ImportFromPem(pem); }
        catch (CryptographicException error) { throw new ClientTlsException("TLS cannot start: a root cannot be used", error); }
        if (roots.Count == 0) throw new ClientTlsException("TLS cannot start: there is no root to trust");
    }

    // Windows takes its suites from the system.
    static CipherSuitesPolicy? MakeSuites() => OperatingSystem.IsLinux() || OperatingSystem.IsMacOS() ? new([
        TlsCipherSuite.TLS_AES_128_GCM_SHA256, TlsCipherSuite.TLS_AES_256_GCM_SHA384, TlsCipherSuite.TLS_CHACHA20_POLY1305_SHA256,
        TlsCipherSuite.TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256, TlsCipherSuite.TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384,
        TlsCipherSuite.TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256, TlsCipherSuite.TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384,
        TlsCipherSuite.TLS_ECDHE_ECDSA_WITH_CHACHA20_POLY1305_SHA256, TlsCipherSuite.TLS_ECDHE_RSA_WITH_CHACHA20_POLY1305_SHA256]) : null;

    internal TlsStream Over(Stream transport, string host)
    {
        // RFC 6066 section 3 and certificates have no dot at the end.
        if (host.EndsWith('.')) host = host[..^1];
        // SslStream adds the peer's certificates to it, so each connection gets its own.
        var trust = new X509ChainPolicy { RevocationMode = X509RevocationMode.NoCheck, DisableCertificateDownloads = true };
        trust.ApplicationPolicy.Add(new(ForServers));
        if (roots != null)
        {
            trust.TrustMode = X509ChainTrustMode.CustomRootTrust;
            trust.CustomTrustStore.AddRange(roots);
        }
        var options = new SslClientAuthenticationOptions
        {
            TargetHost = host,
            EnabledSslProtocols = SslProtocols.Tls12 | SslProtocols.Tls13,
            CertificateChainPolicy = trust,
            RemoteCertificateValidationCallback = (_, certificate, chain, errors) => errors == SslPolicyErrors.None && Fits(host, certificate, chain),
            ApplicationProtocols = [SslApplicationProtocol.Http11],
            CipherSuitesPolicy = Suites,
            AllowRenegotiation = false,
            // Its cache belongs to the process and not to one client, so it could resume for an equal
            // one. On Linux it does not anyway if the suites are ours.
            AllowTlsResume = false
        };
        return new SystemTlsStream(new(transport), options);
    }

    // What SslStream leaves open. On Linux a name that is only in the subject would count, and so
    // would short keys.
    static bool Fits(string host, X509Certificate? certificate, X509Chain? chain) =>
        certificate is X509Certificate2 leaf && leaf.MatchesHostname(host, allowCommonName: false) &&
        chain != null && chain.ChainElements.All(static one => Long(one.Certificate));

    static bool Long(X509Certificate2 certificate)
    {
        using var key = certificate.GetRSAPublicKey();
        return key is not { KeySize: < 2048 };
    }
}

/// <summary>SslStream, with what it does not say. It reports a cut as an ordinary end, and it cannot
/// tell whether a quiet connection has something for us. The stream below it sees both.</summary>
sealed class SystemTlsStream(SystemTlsStream.Below below, SslClientAuthenticationOptions options) : TlsStream(below.Transport)
{
    readonly SslStream tls = new(below, leaveInnerStreamOpen: false);
    // A read that waits below for the peer, begun by Quiet. It takes no content.
    Task? watch;
    int disposed;

    internal override async ValueTask ShakeAsync(CancellationToken cancellation)
    {
        try { await tls.AuthenticateAsClientAsync(options, cancellation); }
        catch (AuthenticationException error) { throw new ClientTlsException($"TLS failed: {error.Message}", error); }
    }

    public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellationToken = default)
    {
        if (buffer.IsEmpty) return 0;
        if (watch is { } running)
        {
            below.Resume(cancellationToken);
            watch = null;
            try { await running; }
            // It began without this token, so SslStream takes the end of the wait for a failure.
            catch (IOException error) when (cancellationToken.IsCancellationRequested) { throw new OperationCanceledException(error.Message, error, cancellationToken); }
        }
        int count = await tls.ReadAsync(buffer, cancellationToken);
        if (count == 0 && below.Ended) throw new EndOfStreamException("The connection was cut without a TLS close message");
        return count;
    }

    internal override bool Quiet()
    {
        if (SocketBelow(below.Transport) is not { } socket) return false;
        try
        {
            // What the socket has is taken in before this returns, because none of it has to wait. If
            // it ever is not, the answer is no, and that costs a connection only.
            below.Watch(socket);
            watch ??= tls.ReadAsync(Memory<byte>.Empty).AsTask();
            return below.Quiet && !watch.IsCompleted && !socket.Poll(0, SelectMode.SelectRead);
        }
        catch (Exception error) when (error is IOException or SocketException or ObjectDisposedException) { return false; }
    }

    public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken cancellationToken = default) => tls.WriteAsync(buffer, cancellationToken);
    public override Task FlushAsync(CancellationToken cancellationToken) => tls.FlushAsync(cancellationToken);

    public override async ValueTask DisposeAsync()
    {
        if (Interlocked.Exchange(ref disposed, 1) != 0) return;
        // RFC 9112 section 9.8. It fails in many ways if the connection has failed already or a
        // writer is stuck, and none of them may keep the transport open.
        try { await tls.ShutdownAsync().WaitAsync(CloseTimeout); }
        catch (Exception) { }
        try { await tls.DisposeAsync(); }
        finally { End(); }
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing && Interlocked.Exchange(ref disposed, 1) == 0)
        {
            tls.Dispose();
            End();
        }
        base.Dispose(disposing);
    }

    void End()
    {
        below.Resume(new(true));
        _ = watch?.ContinueWith(static ended => _ = ended.Exception, TaskScheduler.Default);
    }

    public override bool CanRead => disposed == 0;
    public override bool CanWrite => disposed == 0;

    /// <summary>The transport as SslStream sees it.</summary>
    internal sealed class Below(Stream transport) : Stream
    {
        internal Stream Transport => transport;
        /// <summary>The transport ended, with or without a close message before.</summary>
        internal bool Ended { get; private set; }
        // Set while nobody expects content. Then a read waits here and not at the socket.
        Socket? idle;
        TaskCompletionSource? parked;
        CancellationToken resumed;
        int seen;
        // Where the bytes stand between records (RFC 8446 section 5.1).
        int head, length, left;

        internal bool Quiet => parked != null && head == 0 && left == 0;

        internal void Watch(Socket socket)
        {
            if (idle == null) seen = 0;
            idle = socket;
            if (parked != null && socket.Poll(0, SelectMode.SelectRead)) Go();
        }

        internal void Resume(CancellationToken cancellation)
        {
            idle = null;
            resumed = cancellation;
            Go();
        }

        // The reader goes on inside this call.
        void Go()
        {
            var waiter = parked;
            parked = null;
            waiter?.SetResult();
        }

        public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellationToken = default)
        {
            while (idle is { } socket && !socket.Poll(0, SelectMode.SelectRead))
                await (parked = new()).Task;
            // The read of Quiet had no token. The one who waits for it now has.
            int count = await transport.ReadAsync(buffer, cancellationToken.CanBeCanceled ? cancellationToken : resumed);
            if (count == 0 && !buffer.IsEmpty) Ended = true;
            if (idle != null && (seen += count) > MaxIdle) throw new IOException("The peer sent too much on an idle connection");
            Follow(buffer.Span[..count]);
            return count;
        }

        void Follow(ReadOnlySpan<byte> bytes)
        {
            while (!bytes.IsEmpty)
            {
                if (left > 0)
                {
                    int part = Math.Min(left, bytes.Length);
                    left -= part;
                    bytes = bytes[part..];
                    continue;
                }
                if (head >= 3) length = length << 8 | bytes[0];
                bytes = bytes[1..];
                if (++head == 5) (head, left, length) = (0, length, 0);
            }
        }

        public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken cancellationToken = default) => transport.WriteAsync(buffer, cancellationToken);
        public override Task FlushAsync(CancellationToken cancellationToken) => transport.FlushAsync(cancellationToken);
        public override ValueTask DisposeAsync() => transport.DisposeAsync();

        protected override void Dispose(bool disposing)
        {
            if (disposing) transport.Dispose();
            base.Dispose(disposing);
        }

        public override bool CanRead => true;
        public override bool CanWrite => true;
        public override bool CanSeek => false;
        public override long Length => throw new NotSupportedException();
        public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
        public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
        public override void SetLength(long value) => throw new NotSupportedException();
        public override int Read(byte[] buffer, int offset, int count) => ReadAsync(buffer.AsMemory(offset, count)).AsTask().GetAwaiter().GetResult();
        public override void Write(byte[] buffer, int offset, int count) => WriteAsync(buffer.AsMemory(offset, count)).AsTask().GetAwaiter().GetResult();
        public override void Flush() => transport.Flush();
    }
}
