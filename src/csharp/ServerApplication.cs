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
    private readonly RequestBodyBudget _budget = options.BodyBudget ?? new(options.MaxBufferedBodyBytes);

    // One charge can have two holders. The exchange holds it until the last
    // write. Application code holds it until it returns, even after a
    // deadline has ended the exchange, because it may still use the body.
    internal sealed class Charge(RequestBodyBudget budget, int bytes)
    {
        private int _holders = 1;
        public void Hold() => Interlocked.Increment(ref _holders);
        public void Release()
        {
            if (Interlocked.Decrement(ref _holders) == 0) budget.Return(bytes);
        }
    }

    internal readonly struct Reservation(Wire wire, Charge charge) : IDisposable
    {
        public void Dispose()
        {
            if (charge is null) return;
            wire.BodyCharge = null;
            charge.Release();
        }
    }

    internal Reservation Reserve(Wire wire, int bytes)
    {
        if (bytes == 0) return default;
        if (_budget.TryReserve(bytes)) return new Reservation(wire, wire.BodyCharge = new Charge(_budget, bytes));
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
        var run = wire.BodyCharge is { } charge ? Keep(charge) : handler;
        return wire.DispatchAsync(run, request, head.Close, head.Te, head.Willing, lifetime);
    }

    // Requests without a body take the original delegate and pay nothing. A
    // request with a body cannot switch protocols, so no handoff needs this.
    private RequestHandler Keep(Charge charge) => async (request, token) =>
    {
        charge.Hold();
        try
        {
            var response = await handler(request, token);
            if (response.Producer is { } produce)
                return response.Replace((body, stop) => Finish(charge, produce, body, stop));
            return response;
        }
        finally { charge.Release(); }
    };

    private static async ValueTask Finish(Charge charge, AsyncResponseBodyWriter produce,
        HttpResponseBody body, CancellationToken stop)
    {
        charge.Hold();
        try { await produce(body, stop); }
        finally { charge.Release(); }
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

sealed partial class Wire
{
    // Set while a buffered request holds part of the body budget.
    internal BufferedApplication.Charge? BodyCharge;
}
