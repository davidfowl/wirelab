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
    public HeaderProjection? Projection { get; init; }
    public IReadOnlyDictionary<string, BufferedApplication>? Paths { get; init; }
    public virtual bool CaptureHeaders => false;
    public virtual void ObserveHeader(string name, string value) { }
    public virtual BodyHandling Prepare(in RequestHead head) => BodyHandling.Buffer;

    public virtual ValueTask<Stream> OpenBodyStreamAsync(Wire wire, RequestHead head) => throw new NotSupportedException();
    public virtual Task HandoffAsync(Wire wire, Stream transport) => throw new NotSupportedException();

    public abstract Task<bool> RespondAsync(Wire wire, RequestHead head, HttpField[]? headers,
        BodyBuffer? body, HttpField[] trailers, CancellationTokenSource lifetime);
}

internal sealed class BufferedApplication(RequestHandler handler, ServerOptions options) : ServerApplication
{
    public override string? TunnelAuthority => options.TunnelAuthority;
    public override string? UpgradeProtocol => options.UpgradeProtocol;
    private readonly RequestBodyBudget _budget = options.BodyBudget ?? new(options.MaxBufferedBodyBytes);

    // The exchange owns the bytes through the last write. If cancellation
    // stopped a wait, the application can still be using the request body.
    internal readonly struct Reservation(RequestBodyBudget? budget, int bytes)
    {
        internal void Release(Task? pending)
        {
            if (pending is null) budget?.Return(bytes);
            else _ = ReturnAfterAsync(pending, budget, bytes);
        }

        // Keep only the task and the refund, never the connection. Observe
        // late faults even for an empty request with no bytes to return.
        private static async Task ReturnAfterAsync(Task pending, RequestBodyBudget? budget, int bytes)
        {
            await pending.ConfigureAwait(ConfigureAwaitOptions.SuppressThrowing);
            budget?.Return(bytes);
        }
    }

    internal Reservation Reserve(Wire wire, int bytes)
    {
        if (bytes == 0) return default;
        if (_budget.TryReserve(bytes)) return new Reservation(_budget, bytes);
        wire.Settle(ExchangeOutcome.Overloaded);
        throw new Wire.Rejection(503);
    }

    public override bool CaptureHeaders => true;

    public override Task<bool> RespondAsync(Wire wire, RequestHead head, HttpField[]? headers,
        BodyBuffer? body, HttpField[] trailers, CancellationTokenSource lifetime)
    {
        Wire.OneAuthority(headers!, head);
        var request = new HttpRequest(head.Method, head.Target, head.Path, head.Authority, headers!,
            body?.Retain() ?? ReadOnlyMemory<byte>.Empty,
            trailers)
        {
            UpgradeProtocol = head.UpgradeProtocol
        };
        return wire.DispatchAsync(handler, request, head.Close, head.Te, head.Willing, head.Continue, lifetime);
    }
}

internal sealed class StreamingApplication(StreamingRequestHandler handler, ServerOptions options) : ServerApplication
{
    public override string? TunnelAuthority => options.TunnelAuthority;
    public override string? UpgradeProtocol => options.UpgradeProtocol;
    public override bool CaptureHeaders => true;
    public override BodyHandling Prepare(in RequestHead head) => BodyHandling.Pull;

    public override Task<bool> RespondAsync(Wire wire, RequestHead head, HttpField[]? headers,
        BodyBuffer? body, HttpField[] trailers, CancellationTokenSource lifetime)
    {
        Wire.OneAuthority(headers!, head);
        var request = new HttpRequest(head.Method, head.Target, head.Path, head.Authority, headers!, default, [])
        {
            UpgradeProtocol = head.UpgradeProtocol
        };
        return wire.DispatchAsync(null, request, head.Close, head.Te, head.Willing, head.Continue, lifetime, handler);
    }
}

sealed partial class Wire
{
    // HTTP/1.1 dispatch is sequential. A producer cannot start before its
    // handler finishes, so at most one application wait can outlive a request.
    internal Task? PendingApplication;

    // RFC 9112 §3.2.2. For an absolute-form target, ignore the received Host.
    // A handler that reads the field must not find a second authority (#134).
    internal static void OneAuthority(HttpField[] headers, in RequestHead head)
    {
        if (head.Target[0] is '/' or '*') return;
        for (int i = 0; i < headers.Length; i++)
            if (headers[i].Name == "host") headers[i] = new("host", head.Authority);
    }
}
