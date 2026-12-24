using System;
using System.Collections.Generic;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using Http11;

// Choose a single owner of request content before issuing 100 Continue.
internal enum BodyHandling { Buffer, Drain, Stream, EarlyFinal, Handoff, Pull }

internal readonly record struct RequestHead(
    string Method, string Target, string Path, string Authority,
    bool Close, bool Continue, bool Te, bool Willing, string? UpgradeProtocol);

internal abstract class ServerApplication
{
    public virtual string? TunnelAuthority => null;
    public virtual string? UpgradeProtocol => null;
    public virtual bool CaptureHeaders => false;
    public virtual void ObserveHeader(string name, string value) { }
    public virtual BodyHandling Prepare(in RequestHead head) => BodyHandling.Buffer;

    public virtual ValueTask<Stream> OpenBodyStreamAsync(Wire wire, RequestHead head) => throw new NotSupportedException();
    public virtual Task HandoffAsync(Wire wire, Stream transport) => throw new NotSupportedException();

    public abstract Task<bool> RespondAsync(Wire wire, RequestHead head, List<HttpField>? headers,
        BodyBuffer? body, Wire.Trailer[] trailers, CancellationTokenSource lifetime);
}

internal sealed class BufferedApplication(RequestHandler handler, ServerOptions options) : ServerApplication
{
    public override string? TunnelAuthority => options.TunnelAuthority;
    public override string? UpgradeProtocol => options.UpgradeProtocol;
    private long _available = options.MaxBufferedBodyBytes;

    internal readonly struct Reservation(BufferedApplication owner, int bytes) : IDisposable
    {
        public void Dispose()
        {
            if (bytes != 0) Interlocked.Add(ref owner._available, bytes);
        }
    }

    internal Reservation Reserve(Wire wire, int bytes)
    {
        if (bytes == 0) return default;
        long free = Volatile.Read(ref _available);
        while (free >= bytes)
        {
            long observed = Interlocked.CompareExchange(ref _available, free - bytes, free);
            if (observed == free) return new Reservation(this, bytes);
            free = observed;
        }
        wire.Settle(ExchangeOutcome.Overloaded);
        throw new Wire.Rejection(503);
    }

    public override bool CaptureHeaders => true;

    public override Task<bool> RespondAsync(Wire wire, RequestHead head, List<HttpField>? headers,
        BodyBuffer? body, Wire.Trailer[] trailers, CancellationTokenSource lifetime)
    {
        var request = new HttpRequest(head.Method, head.Target, head.Path, head.Authority, headers!,
            body?.Retain() ?? ReadOnlyMemory<byte>.Empty,
            Array.ConvertAll(trailers, t => new HttpField(t.Name, t.Value)))
        {
            UpgradeProtocol = head.UpgradeProtocol
        };
        return wire.DispatchAsync(handler, request, head.Close, head.Te, head.Willing, lifetime);
    }
}

internal sealed class StreamingApplication(StreamingRequestHandler handler, ServerOptions options) : ServerApplication
{
    public override string? TunnelAuthority => options.TunnelAuthority;
    public override string? UpgradeProtocol => options.UpgradeProtocol;
    public override bool CaptureHeaders => true;
    public override BodyHandling Prepare(in RequestHead head) => BodyHandling.Pull;

    public override Task<bool> RespondAsync(Wire wire, RequestHead head, List<HttpField>? headers,
        BodyBuffer? body, Wire.Trailer[] trailers, CancellationTokenSource lifetime)
    {
        var request = new HttpRequest(head.Method, head.Target, head.Path, head.Authority, headers!, default, [])
        {
            UpgradeProtocol = head.UpgradeProtocol
        };
        return wire.DispatchAsync(null, request, head.Close, head.Te, head.Willing, lifetime, handler);
    }
}
