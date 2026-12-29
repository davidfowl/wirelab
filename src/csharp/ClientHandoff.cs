using System;
using System.Collections.Generic;
using System.IO;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

/// <summary>Owns the duplex stream after HTTP processing has ended.</summary>
public sealed class ClientHandoff : IAsyncDisposable
{
    internal ClientHandoff(int status, IReadOnlyList<HttpField> headers, Stream stream) =>
        (StatusCode, Headers, Stream) = (status, headers, stream);

    public int StatusCode { get; }
    public IReadOnlyList<HttpField> Headers { get; }
    public Stream Stream { get; }
    public ValueTask DisposeAsync() => Stream.DisposeAsync();
}

/// <summary>A CONNECT or Upgrade request with the caller's own fields, such as
/// Proxy-Authorization or Sec-WebSocket-Key. The client writes Host, Connection and Upgrade.</summary>
public sealed class ClientHandshake
{
    ClientHandshake(string? target, string? protocol) => (Target, Protocol) = (target, protocol);

    /// <summary>CONNECT to a destination host:port, or to the connection's own authority.</summary>
    public static ClientHandshake Tunnel(string? destination = null) => new(destination, null);

    /// <summary>A bodyless GET that offers one protocol, with an optional case-sensitive version.</summary>
    public static ClientHandshake Upgrade(string target, string protocol)
    {
        ArgumentNullException.ThrowIfNull(target);
        ArgumentNullException.ThrowIfNull(protocol);
        return new(target, protocol);
    }

    internal string? Target { get; }
    internal string? Protocol { get; }
    public List<HttpField> Headers { get; } = [];
}

/// <summary>Exactly one of the two is set.</summary>
public sealed class ClientHandshakeResult
{
    /// <summary>The peer switched. Use this stream for everything that follows.</summary>
    public ClientHandoff? Handoff { get; internal init; }
    /// <summary>The peer's complete final reply. It did not switch, and the connection has ended.</summary>
    public ClientResponse? Refusal { get; internal init; }
}

public sealed partial class ClientConnection
{
    /// <summary>Send a CONNECT or Upgrade request and return the new stream or the peer's refusal.
    /// Local validation failure leaves the connection usable. A reply that breaks framing throws.</summary>
    public async ValueTask<ClientHandshakeResult> HandshakeAsync(ClientHandshake handshake, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(handshake);
        try
        {
            return new() { Handoff = await HandoffAsync(handshake.Target ?? authority, handshake.Protocol, cancellationToken, handshake) };
        }
        catch (Wire.SwitchRefused refused) { return new() { Refusal = refused.Response }; }
        catch (Wire.Rejection ex)
        {
            throw new InvalidDataException("Response exceeds the configured limits", ex);
        }
    }

    /// <summary>Request a tunnel to this connection's authority through the supplied transport.</summary>
    public ValueTask<ClientHandoff> OpenTunnelAsync(CancellationToken cancellationToken = default) =>
        HandoffAsync(authority, null, cancellationToken);

    /// <summary>Request CONNECT to a destination host:port over this transport.
    /// Local validation failure leaves the default authority and connection intact.</summary>
    public ValueTask<ClientHandoff> OpenTunnelToAsync(string destination, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(destination);
        return HandoffAsync(destination, null, cancellationToken);
    }

    /// <summary>Send a bodyless GET offering one protocol, with an optional case-sensitive version.</summary>
    public ValueTask<ClientHandoff> UpgradeAsync(string target, string protocol, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(protocol);
        return HandoffAsync(target, protocol, cancellationToken);
    }

    // Only a caller with its own handshake gets to read a refusal.
    async ValueTask<ClientHandoff> HandoffAsync(string target, string? protocol, CancellationToken cancellation,
        ClientHandshake? custom = null)
    {
        if (Interlocked.CompareExchange(ref state, Busy, Ready) != Ready)
            throw new InvalidOperationException("Connection is busy or closed");
        bool attempted = false;
        try
        {
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
            timeout.CancelAfter(options.ExchangeTimeout);
            using var wire = new Wire(transport, timeout.Token) { RefusalLimit = custom == null ? null : Math.Min(options.MaxResponseBodyBytes, Limits.BodyBytes) };
            wire.PrepareSwitch(authority, target, protocol);
            wire.FinishSwitch(protocol, custom?.Headers ?? []);
            timeout.Token.ThrowIfCancellationRequested();
            attempted = true;
            CheckUnread();
            var result = await wire.SwitchAsync(protocol, options);
            // A stream may return a valid switching head after cancellation.
            // Sample the exchange token before committing to the new owner.
            timeout.Token.ThrowIfCancellationRequested();
            // DisposeAsync and the new protocol compete for one ownership
            // transition. Never return a stream if disposal already won.
            if (Interlocked.CompareExchange(ref state, Closed, Busy) != Busy)
                throw new ObjectDisposedException(nameof(ClientConnection));
            return result;
        }
        finally
        {
            if (!attempted) Interlocked.CompareExchange(ref state, Ready, Busy);
            else if (Volatile.Read(ref state) == Busy) await RetireAsync();
        }
    }
}

// The peer can send opaque bytes with the last LF of the switching head.
// Drain that prefix once before consulting the transport, even on short reads.
internal sealed class PrefixedStream(Stream inner, ReadOnlyMemory<byte> prefix) : Stream
{
    int disposed;
    // The transport, once the prefix was read.
    internal Stream? Rest => prefix.IsEmpty ? inner : null;
    Stream Transport
    {
        get
        {
            ObjectDisposedException.ThrowIf(disposed != 0, this);
            return inner;
        }
    }

    public override bool CanRead => disposed == 0 && inner.CanRead;
    public override bool CanWrite => disposed == 0 && inner.CanWrite;
    public override bool CanSeek => false;
    public override long Length => throw new NotSupportedException();
    public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
    public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
    public override void SetLength(long value) => throw new NotSupportedException();

    int Drain(Span<byte> destination)
    {
        int count = Math.Min(prefix.Length, destination.Length);
        prefix.Span[..count].CopyTo(destination);
        prefix = count == prefix.Length ? default : prefix[count..];
        return count;
    }

    public override int Read(Span<byte> buffer)
    {
        ObjectDisposedException.ThrowIf(disposed != 0, this);
        return prefix.IsEmpty ? inner.Read(buffer) : Drain(buffer);
    }

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellationToken = default)
    {
        ObjectDisposedException.ThrowIf(disposed != 0, this);
        if (cancellationToken.IsCancellationRequested) return ValueTask.FromCanceled<int>(cancellationToken);
        return prefix.IsEmpty ? inner.ReadAsync(buffer, cancellationToken) : new(Drain(buffer.Span));
    }

    public override int Read(byte[] buffer, int offset, int count) => Read(buffer.AsSpan(offset, count));
    public override Task<int> ReadAsync(byte[] buffer, int offset, int count, CancellationToken cancellationToken) =>
        ReadAsync(buffer.AsMemory(offset, count), cancellationToken).AsTask();
    public override void Write(byte[] buffer, int offset, int count) => Transport.Write(buffer, offset, count);
    public override void Write(ReadOnlySpan<byte> buffer) => Transport.Write(buffer);
    public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken cancellationToken = default) =>
        Transport.WriteAsync(buffer, cancellationToken);
    public override Task WriteAsync(byte[] buffer, int offset, int count, CancellationToken cancellationToken) =>
        Transport.WriteAsync(buffer, offset, count, cancellationToken);
    public override void Flush() => Transport.Flush();
    public override Task FlushAsync(CancellationToken cancellationToken) => Transport.FlushAsync(cancellationToken);

    protected override void Dispose(bool disposing)
    {
        if (disposing && Interlocked.Exchange(ref disposed, 1) == 0) inner.Dispose();
        base.Dispose(disposing);
    }

    public override ValueTask DisposeAsync() =>
        Interlocked.Exchange(ref disposed, 1) == 0 ? inner.DisposeAsync() : default;
}
