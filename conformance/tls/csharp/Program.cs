// A client for run.py on .NET's SslStream. SslStream reports a cut connection as an ordinary
// end, so a stream below it notes whether the transport ended first (spec/TLS.md).
using System.Net.Security;
using System.Net.Sockets;
using System.Security.Authentication;
using System.Security.Cryptography.X509Certificates;
using System.Text;

Console.WriteLine(await Get(int.Parse(args[0]), args[1], args[2], double.Parse(args[3])));

static async Task<string> Get(int port, string host, string roots, double seconds)
{
    using var socket = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp) { NoDelay = true };
    await socket.ConnectAsync("127.0.0.1", port);
    var below = new Below(socket);
    await using var tls = new SslStream(below);
    using var clock = new CancellationTokenSource(TimeSpan.FromSeconds(seconds));
    var trust = new X509ChainPolicy
    {
        TrustMode = X509ChainTrustMode.CustomRootTrust, RevocationMode = X509RevocationMode.NoCheck,
        DisableCertificateDownloads = true,
    };
    trust.CustomTrustStore.ImportFromPemFile(roots);
    trust.ApplicationPolicy.Add(new("1.3.6.1.5.5.7.3.1"));
#pragma warning disable CA1416 // Linux and macOS only
    var suites = new CipherSuitesPolicy([
        TlsCipherSuite.TLS_AES_128_GCM_SHA256, TlsCipherSuite.TLS_AES_256_GCM_SHA384, TlsCipherSuite.TLS_CHACHA20_POLY1305_SHA256,
        TlsCipherSuite.TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256, TlsCipherSuite.TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384,
        TlsCipherSuite.TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256, TlsCipherSuite.TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384,
        TlsCipherSuite.TLS_ECDHE_ECDSA_WITH_CHACHA20_POLY1305_SHA256, TlsCipherSuite.TLS_ECDHE_RSA_WITH_CHACHA20_POLY1305_SHA256]);
#pragma warning restore CA1416
    try
    {
        await tls.AuthenticateAsClientAsync(new SslClientAuthenticationOptions
        {
            TargetHost = host, EnabledSslProtocols = SslProtocols.Tls12 | SslProtocols.Tls13, CertificateChainPolicy = trust,
            // Without this a name that is only in the subject counts, as X509_check_host documents.
            RemoteCertificateValidationCallback = (_, certificate, chain, errors) => errors == SslPolicyErrors.None &&
                certificate is X509Certificate2 leaf && leaf.MatchesHostname(host, allowCommonName: false) &&
                chain!.ChainElements.All(one => one.Certificate.GetRSAPublicKey() is not { KeySize: < 2048 }),
            ApplicationProtocols = [SslApplicationProtocol.Http11], CipherSuitesPolicy = suites, AllowRenegotiation = false,
        }, clock.Token);
    }
    catch (Exception error) when (error is AuthenticationException or IOException or OperationCanceledException)
    {
        Console.Error.WriteLine(error.Message);
        return "refused";
    }
    var data = new MemoryStream();
    try
    {
        await tls.WriteAsync(Encoding.ASCII.GetBytes($"GET / HTTP/1.1\r\nHost: {host}:{port}\r\nConnection: close\r\n\r\n"), clock.Token);
        var piece = new byte[65536];
        while (true)
        {
            int n = await tls.ReadAsync(piece, clock.Token);
            if (n == 0) break;
            data.Write(piece, 0, n);
            var (_, declared, got) = Look(data);
            if (declared is long all && got >= all) return $"whole {got}";
        }
    }
    catch (Exception error) when (error is IOException or OperationCanceledException)
    {
        Console.Error.WriteLine(error.Message);
        return "cut";
    }
    var (head, length, body) = Look(data);
    // The close message came if TLS ended before the transport did.
    return head && length is null && !below.Ended ? $"whole {body}" : "cut";
}

static (bool Head, long? Length, long Body) Look(MemoryStream data)
{
    string text = Encoding.Latin1.GetString(data.GetBuffer(), 0, (int)data.Length);
    int end = text.IndexOf("\r\n\r\n", StringComparison.Ordinal);
    if (end < 0) return (false, null, 0);
    foreach (string line in text[..end].Split("\r\n"))
        if (line.StartsWith("content-length:", StringComparison.OrdinalIgnoreCase))
            return (true, long.Parse(line.AsSpan(15)), data.Length - end - 4);
    return (true, null, data.Length - end - 4);
}

sealed class Below(Socket socket) : NetworkStream(socket)
{
    internal bool Ended;

    public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellation = default)
    {
        int n = await base.ReadAsync(buffer, cancellation);
        if (n == 0 && buffer.Length != 0) Ended = true;
        return n;
    }
}
