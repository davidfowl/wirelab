using System;
using System.Buffers;
using System.IO;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

public sealed record ClientTlsOptions
{
    /// <summary>Certificates in PEM to trust instead of the system's.</summary>
    public string? Roots { get; init; }
    /// <summary>Use <see cref="System.Net.Security.SslStream"/> even if our library is there, for example
    /// where the system's own cryptography is required. It is slower and resumes no sessions.</summary>
    public bool UseSslStream { get; init; }
}

/// <summary>TLS failed. During the handshake that means that no request was sent.</summary>
public sealed class ClientTlsException(string message, Exception? inner = null) : IOException(message, inner);

/// <summary>TLS for the connections to one host. The certificate and the name are always checked.
/// Sessions are resumed only by connections from the same instance. See spec/TLS.md.</summary>
/// <remarks>It uses the native library of src/tls, and SslStream if that is not beside the program.</remarks>
public sealed class ClientTls
{
    // One of the two is null.
    readonly TlsNative.Client? client;
    readonly SystemTls? system;
    readonly string? name;

    /// <param name="host">The host name or IP address that the certificate must be for.</param>
    /// <param name="options">Without them the system's roots count.</param>
    public ClientTls(string host, ClientTlsOptions? options = null)
    {
        ArgumentException.ThrowIfNullOrEmpty(host);
        name = host;
        (client, system) = Create(host, options ?? new());
    }

    // For ClientHosts. Every host has its own sessions, but they share the roots and a limit.
    internal ClientTls(ClientTlsOptions options) => (client, system) = Create(null, options);

    static (TlsNative.Client?, SystemTls?) Create(string? host, ClientTlsOptions options)
    {
        if (!options.UseSslStream)
        {
            try { return (TlsNative.Client.Create(host, options.Roots), null); }
            catch (DllNotFoundException) { } // Any other failure is one to report.
        }
        return (null, new(host, options.Roots));
    }

    /// <summary>Whether this one uses SslStream.</summary>
    public bool UsesSslStream => system != null;

    /// <summary>As <see cref="ClientConnect.To"/>, with TLS on each connection. Its token bounds the
    /// handshake too.</summary>
    public static Func<CancellationToken, ValueTask<Stream>> To(string host, int port, ClientTlsOptions? options = null, ClientConnectOptions? connect = null)
    {
        var open = ClientConnect.To(host, port, connect);
        var tls = new ClientTls(host, options);
        return async cancellation => await tls.OverAsync(await open(cancellation), cancellation);
    }

    /// <summary>Do a handshake over a connected stream, such as a tunnel through a proxy, and return
    /// the stream for a <see cref="ClientConnection"/>. It owns the transport, and so does this
    /// function: if it fails, the transport is closed.</summary>
    public ValueTask<Stream> OverAsync(Stream transport, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(transport);
        return OverAsync(transport, null, cancellationToken);
    }

    // The host is null if the constructor got it.
    internal async ValueTask<Stream> OverAsync(Stream transport, string? host, CancellationToken cancellationToken)
    {
        TlsStream? stream = null;
        try
        {
            stream = system?.Over(transport, host ?? name!) ?? new NativeTlsStream(transport, TlsNative.Connection.Create(client!, host));
            await stream.ShakeAsync(cancellationToken);
            return stream;
        }
        catch
        {
            try { await (stream ?? transport).DisposeAsync(); }
            catch (Exception) { } // The first error is the one to report.
            throw;
        }
    }
}

/// <summary>What a client needs besides reading and writing. A read of 0 bytes is the end that the
/// peer announced, and a cut is an exception.</summary>
abstract class TlsStream(Stream transport) : Stream
{
    // What an idle connection may bring besides content, such as tickets.
    protected const int MaxIdle = 1 << 16;
    protected static readonly TimeSpan CloseTimeout = TimeSpan.FromSeconds(1);

    internal abstract ValueTask ShakeAsync(CancellationToken cancellation);

    /// <summary>Whether it is possible to ask <see cref="Quiet"/>.</summary>
    internal bool Checkable => SocketBelow(transport) != null;

    /// <summary>Whether the peer has sent nothing since the last reply. Tickets are taken in and do not
    /// count. Part of a record does. Nobody else may read meanwhile.</summary>
    internal abstract bool Quiet();

    protected static Socket? SocketBelow(Stream stream) => stream switch
    {
        NetworkStream network => network.Socket,
        PrefixedStream { Rest: { } inner } => SocketBelow(inner),
        _ => null
    };

    public override bool CanSeek => false;
    public override long Length => throw new NotSupportedException();
    public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
    public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
    public override void SetLength(long value) => throw new NotSupportedException();
    public abstract override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellationToken = default);
    public abstract override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken cancellationToken = default);
    public override Task<int> ReadAsync(byte[] buffer, int offset, int count, CancellationToken cancellationToken) =>
        ReadAsync(buffer.AsMemory(offset, count), cancellationToken).AsTask();
    public override Task WriteAsync(byte[] buffer, int offset, int count, CancellationToken cancellationToken) =>
        WriteAsync(buffer.AsMemory(offset, count), cancellationToken).AsTask();
    public override int Read(byte[] buffer, int offset, int count) => ReadAsync(buffer, offset, count, default).GetAwaiter().GetResult();
    public override void Write(byte[] buffer, int offset, int count) => WriteAsync(buffer, offset, count, default).GetAwaiter().GetResult();
    public override void Flush() => FlushAsync(default).GetAwaiter().GetResult();
}

/// <summary>Moves bytes between a transport and the native library. One read and one write may run
/// at once. The library does not wait, so it is only called under a lock that is held briefly.</summary>
sealed class NativeTlsStream(Stream transport, TlsNative.Connection connection) : TlsStream(transport)
{
    // The base class keeps one too, for its own question.
    readonly Stream transport = transport;
    // The largest record: a head, 2^14 bytes and what TLS 1.2 may add (RFC 5246 section 6.2.3).
    const int Record = 5 + (1 << 14) + 2048;

    readonly Lock gate = new();
    readonly SemaphoreSlim writing = new(1);
    // Ciphertext that the library did not take, because plaintext waited.
    byte[]? held;
    int from, to;
    // A write that stopped halfway leaves a record that nobody can finish.
    bool broken;
    int disposed;

    internal override async ValueTask ShakeAsync(CancellationToken cancellation)
    {
        while (true)
        {
            bool shaking;
            lock (gate) shaking = connection.Shaking;
            await FlushAsync(cancellation);
            if (!shaking) return;
            await FillAsync(cancellation);
        }
    }

    // Read once from the transport. A cut is never an end (RFC 9112 section 9.8).
    async ValueTask FillAsync(CancellationToken cancellation)
    {
        var buffer = ArrayPool<byte>.Shared.Rent(Record);
        bool keep = false;
        try
        {
            int count = await transport.ReadAsync(buffer, cancellation);
            if (count == 0) throw new EndOfStreamException("The connection was cut without a TLS close message");
            lock (gate)
            {
                int taken = connection.Put(buffer.AsSpan(0, count));
                if (taken == count) return;
                (held, from, to, keep) = (buffer, taken, count, true);
            }
        }
        finally { if (!keep) ArrayPool<byte>.Shared.Return(buffer); }
    }

    // The caller has the lock. False if the library took nothing.
    bool PutHeldLocked()
    {
        int taken = connection.Put(held.AsSpan(from, to - from));
        from += taken;
        if (from == to) DropLocked();
        return taken > 0;
    }

    void DropLocked()
    {
        if (held != null) ArrayPool<byte>.Shared.Return(held);
        held = null;
    }

    public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        if (buffer.IsEmpty) return 0;
        while (true)
        {
            lock (gate)
            {
                while (true)
                {
                    int count = connection.Read(buffer.Span);
                    if (count >= 0) return count;
                    if (held == null) break;
                    if (!PutHeldLocked()) throw new ClientTlsException("TLS took no bytes");
                }
            }
            await FillAsync(cancellationToken);
        }
    }

    public override async ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken cancellationToken = default)
    {
        await writing.WaitAsync(cancellationToken);
        try
        {
            while (!buffer.IsEmpty)
            {
                int taken;
                lock (gate) taken = connection.Write(buffer.Span[..Math.Min(buffer.Length, 1 << 14)]);
                await SendAsync(cancellationToken);
                buffer = buffer[taken..];
            }
        }
        finally { writing.Release(); }
    }

    // Everything the library wants to send. The caller has the right to write.
    async ValueTask SendAsync(CancellationToken cancellation)
    {
        if (broken) throw new IOException("An earlier write did not end");
        var buffer = ArrayPool<byte>.Shared.Rent(Record);
        try
        {
            while (true)
            {
                int count;
                lock (gate) count = connection.Take(buffer);
                if (count == 0) return;
                broken = true;
                await transport.WriteAsync(buffer.AsMemory(0, count), cancellation);
                broken = false;
            }
        }
        finally { ArrayPool<byte>.Shared.Return(buffer); }
    }

    public override async Task FlushAsync(CancellationToken cancellationToken)
    {
        await writing.WaitAsync(cancellationToken);
        try { await SendAsync(cancellationToken); }
        finally { writing.Release(); }
        await transport.FlushAsync(cancellationToken);
    }

    // For an alert or the close message. It never waits for a writer, who may be stuck, and not
    // long for the peer.
    async ValueTask TryFlushAsync()
    {
        if (!writing.Wait(0)) return;
        try
        {
            using var timeout = new CancellationTokenSource(CloseTimeout);
            await SendAsync(timeout.Token);
        }
        catch (Exception error) when (error is IOException or OperationCanceledException or ObjectDisposedException) { }
        finally { writing.Release(); }
    }

    internal override bool Quiet()
    {
        if (SocketBelow(transport) is not { } socket) return false;
        var buffer = ArrayPool<byte>.Shared.Rent(Record);
        try
        {
            for (int seen = 0; seen < MaxIdle;)
            {
                if (!socket.Poll(0, SelectMode.SelectRead))
                {
                    lock (gate) return held == null && connection.Quiet;
                }
                // Nothing can take these bytes from us, so this does not block. 0 is the end.
                int count = socket.Available == 0 ? 0 : socket.Receive(buffer);
                if (count == 0) return false;
                seen += count;
                lock (gate)
                {
                    if (held != null || connection.Put(buffer.AsSpan(0, count)) != count) return false;
                }
            }
            return false;
        }
        catch (Exception error) when (error is IOException or SocketException or ObjectDisposedException) { return false; }
        finally { ArrayPool<byte>.Shared.Return(buffer); }
    }

    public override async ValueTask DisposeAsync()
    {
        if (Interlocked.Exchange(ref disposed, 1) != 0) return;
        // RFC 9112 section 9.8. The peer should learn that this is the end and not a cut. After
        // a failure an alert is waiting instead, which says why.
        lock (gate) connection.Finish();
        await TryFlushAsync();
        try { await transport.DisposeAsync(); }
        finally { Free(); }
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing && Interlocked.Exchange(ref disposed, 1) == 0)
        {
            transport.Dispose();
            Free();
        }
        base.Dispose(disposing);
    }

    void Free()
    {
        lock (gate)
        {
            connection.Dispose();
            DropLocked();
        }
    }

    public override bool CanRead => disposed == 0;
    public override bool CanWrite => disposed == 0;
}

/// <summary>The functions of src/tls/src/lib.rs. Nothing outside this class passes it a pointer.</summary>
static class TlsNative
{
    const string Library = "http11_tls";
    const int Failed = -1, More = -2;

    internal sealed class Client() : SafeHandle(0, true)
    {
        public override bool IsInvalid => handle == 0;

        internal static Client Create(string? host, string? roots)
        {
            byte[] name = Encoding.UTF8.GetBytes(host ?? ""), pem = Encoding.UTF8.GetBytes(roots ?? ""), error = new byte[512];
            var client = http11_tls_client(host == null ? null : name, name.Length, roots == null ? null : pem.Length == 0 ? new byte[1] : pem, pem.Length, error, error.Length, out nint used);
            if (!client.IsInvalid) return client;
            client.Dispose();
            throw new ClientTlsException($"TLS cannot start: {Encoding.UTF8.GetString(error, 0, (int)used)}");
        }

        protected override bool ReleaseHandle()
        {
            http11_tls_client_free(handle);
            return true;
        }
    }

    // Not safe for two threads at once. TlsStream has the lock.
    internal sealed class Connection() : SafeHandle(0, true)
    {
        public override bool IsInvalid => handle == 0;

        internal static Connection Create(Client client, string? host)
        {
            var name = Encoding.UTF8.GetBytes(host ?? "");
            var connection = host == null ? http11_tls_connect(client) : http11_tls_connect_to(client, name, name.Length);
            if (!connection.IsInvalid) return connection;
            connection.Dispose();
            throw new ClientTlsException(host == null ? "TLS cannot start" : "TLS cannot start: the host is not a name or an address");
        }

        internal bool Shaking => Check(http11_tls_shaking(this)) == 1;
        internal bool Quiet => Check(http11_tls_quiet(this)) == 1;
        internal int Put(ReadOnlySpan<byte> bytes) => Check(http11_tls_put(this, in MemoryMarshal.GetReference(bytes), bytes.Length));
        internal int Write(ReadOnlySpan<byte> bytes) => Check(http11_tls_write(this, in MemoryMarshal.GetReference(bytes), bytes.Length));
        internal int Take(Span<byte> room) => Check(http11_tls_take(this, ref MemoryMarshal.GetReference(room), room.Length));

        /// <summary>0 for the end that the peer announced, and less if more bytes are needed.</summary>
        internal int Read(Span<byte> room)
        {
            nint count = http11_tls_read(this, ref MemoryMarshal.GetReference(room), room.Length);
            return count == More ? More : Check(count);
        }

        // It fails if the connection has failed already. Then there is an alert instead.
        internal void Finish() => _ = http11_tls_close(this);

        int Check(nint result)
        {
            if (result >= 0) return (int)result;
            var text = new byte[512];
            nint size = http11_tls_error(this, text, text.Length);
            throw new ClientTlsException($"TLS failed: {Encoding.UTF8.GetString(text, 0, (int)size)}");
        }

        protected override bool ReleaseHandle()
        {
            http11_tls_free(handle);
            return true;
        }
    }

    [DllImport(Library)] static extern Client http11_tls_client(byte[]? host, nint hostSize, byte[]? roots, nint rootsSize, byte[] error, nint errorSize, out nint used);
    [DllImport(Library)] static extern void http11_tls_client_free(nint client);
    [DllImport(Library)] static extern Connection http11_tls_connect(Client client);
    [DllImport(Library)] static extern Connection http11_tls_connect_to(Client client, byte[] host, nint hostSize);
    [DllImport(Library)] static extern nint http11_tls_put(Connection connection, ref readonly byte bytes, nint size);
    [DllImport(Library)] static extern nint http11_tls_read(Connection connection, ref byte room, nint size);
    [DllImport(Library)] static extern nint http11_tls_write(Connection connection, ref readonly byte bytes, nint size);
    [DllImport(Library)] static extern nint http11_tls_take(Connection connection, ref byte room, nint size);
    [DllImport(Library)] static extern nint http11_tls_shaking(Connection connection);
    [DllImport(Library)] static extern nint http11_tls_quiet(Connection connection);
    [DllImport(Library)] static extern nint http11_tls_close(Connection connection);
    [DllImport(Library)] static extern nint http11_tls_error(Connection connection, byte[] room, nint size);
    [DllImport(Library)] static extern void http11_tls_free(nint connection);
}
