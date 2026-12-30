using System;
using System.Collections.Generic;
using System.IO;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;
using Http11;

// Choose a single owner of request content before issuing 100 Continue.
internal enum BodyHandling { Buffer, Pull }

internal readonly record struct RequestHead(
    string Method, string Target, string Path, string Authority,
    bool Close, bool Continue, bool Te, bool Willing, string? UpgradeProtocol);

internal abstract class ServerApplication(RequestConcurrencyBudget? requests = null)
{
    public virtual string? TunnelAuthority => null;
    public virtual string? UpgradeProtocol => null;
    public HeaderProjection? Projection { get; init; }
    public IReadOnlyDictionary<string, BufferedApplication>? Paths { get; init; }
    public Dictionary<(string Method, string Path), ServerApplication>? Endpoints { get; init; }
    public int? BodyLimit { get; init; }
    public RequestConcurrencyBudget? Slots { get; init; } = requests;
    protected virtual RequestBodyBudget? Budget => null;
    public virtual bool CaptureHeaders => false;
    public virtual void ObserveHeader(string name, string value) { }
    public virtual (BodyHandling Handling, bool SendContinue) Prepare(in RequestHead head) =>
        (BodyHandling.Buffer, head.Continue);

    // One grant covers buffered bytes and in-flight work through the last
    // write. A cancelled wait can leave a callback using the grant.
    internal readonly struct Reservation(RequestBodyBudget? budget, int bytes, RequestConcurrencyBudget? slots = null)
    {
        internal void Release(Task? pending)
        {
            if (pending is null) Return();
            else _ = ReturnAfterAsync(pending, this);
        }

        void Return()
        {
            budget?.Return(bytes);
            slots?.Exit();
        }

        // Retain only the task and the grant, never the connection.
        private static async Task ReturnAfterAsync(Task pending, Reservation grant)
        {
            await pending.ConfigureAwait(ConfigureAwaitOptions.SuppressThrowing);
            grant.Return();
        }
    }

    internal Reservation Reserve(Wire wire, int bytes)
    {
        if (Slots == null || Slots.TryEnter())
        {
            if (bytes == 0 || Budget is not { } budget) return new Reservation(null, 0, Slots);
            if (budget.TryReserve(bytes)) return new Reservation(budget, bytes, Slots);
            Slots?.Exit();
        }
        wire.Settle(ExchangeOutcome.Overloaded);
        throw new Wire.Rejection(503);
    }

    public abstract Task<bool> RespondAsync(Wire wire, RequestHead head, HttpField[]? headers,
        BodyBuffer? body, HttpField[] trailers, CancellationTokenSource lifetime);
}

internal abstract class HandlerApplication(ServerOptions options) : ServerApplication(options.RequestConcurrency)
{
    public override string? TunnelAuthority => options.TunnelAuthority;
    public override string? UpgradeProtocol => options.UpgradeProtocol;
    public override bool CaptureHeaders => true;

    public override Task<bool> RespondAsync(Wire wire, RequestHead head, HttpField[]? headers,
        BodyBuffer? body, HttpField[] trailers, CancellationTokenSource lifetime) =>
        RespondCore(wire, head, headers!, body, trailers, lifetime, default);

    internal Task<bool> RespondCore(Wire wire, RequestHead head, HttpField[] headers,
        BodyBuffer? body, HttpField[] trailers, CancellationTokenSource lifetime, ReadOnlyMemory<byte> input)
    {
        Wire.OneAuthority(headers, head);
        return wire.DispatchAsync(this, head, headers, body, trailers, lifetime, input);
    }
}

internal sealed class BufferedApplication(RequestHandler handler, ServerOptions options) : HandlerApplication(options)
{
    internal readonly RequestHandler Handler = handler;
    protected override RequestBodyBudget Budget { get; } = options.BodyBudget ?? new(options.MaxBufferedBodyBytes);
}

internal sealed class BorrowedApplication(BorrowedRequestHandler handler, EndpointField field, ServerOptions options)
    : HandlerApplication(options)
{
    internal readonly BorrowedRequestHandler Handler = handler;
    internal readonly EndpointField Field = field;
    // Only EndpointPlan constructs this application, with a shared budget.
    protected override RequestBodyBudget Budget { get; } = options.BodyBudget ?? throw new InvalidOperationException();
}

internal sealed class StreamingApplication(StreamingRequestHandler handler, ServerOptions options) : HandlerApplication(options)
{
    internal readonly StreamingRequestHandler Handler = handler;
    readonly bool late = options.ContinueOnRead;
    public override (BodyHandling Handling, bool SendContinue) Prepare(in RequestHead head) =>
        (BodyHandling.Pull, head.Continue && !late);
}

sealed partial class Wire
{
    // HTTP/1.1 dispatch is sequential. A producer cannot start before its
    // handler finishes, so at most one application wait can outlive a request.
    internal Task? PendingApplication;

    // ServerOptions.ContinueOnRead. The same message as Session sends, only later.
    internal async ValueTask GrantAsync()
    {
        await Write("HTTP/1.1 100 Continue\r\n\r\n");
        token.ThrowIfCancellationRequested();
        await transport.FlushAsync(token);
        token.ThrowIfCancellationRequested();
    }

    // For Proxy. RFC 9110 §15.2 gives an HTTP/1.0 client none.
    internal async ValueTask InterimAsync(ReadOnlyMemory<byte> head, CancellationToken cancellation)
    {
        if (legacyPeer) return;
        await transport.WriteAsync(head, cancellation);
        await transport.FlushAsync(cancellation);
    }

    // For Proxy, which looks at the socket while the origin is slow.
    internal Stream Peer => transport;

    // Wait for bytes and take none, so that giving up leaves nothing behind.
    // Another kind of stream has no such wait, and its next read is not cancelable.
    internal async ValueTask WaitInputAsync(CancellationToken cancellation)
    {
        if (transport is not (NetworkStream or WatchedStream)) return;
        while (true)
        {
            // Take the line end after a chunk. With only that here, the read would go on to
            // wait for the next size, and a wait inside a read cannot be ended early.
            if (afterChunk && payloadLeft == 0 && input.AsSpan(pos, end - pos).StartsWith("\r\n"u8))
            {
                pos += 2;
                afterChunk = false;
            }
            if (pos != end) return;
            _ = await transport.ReadAsync(Memory<byte>.Empty, cancellation);
            if (!afterChunk || payloadLeft != 0) return;
            try { await Fill(); }
            catch (IOException) { return; } // The next read finds the same.
        }
    }

    // RFC 9112 §3.2.2. For an absolute-form target, ignore the received Host.
    // A handler that reads the field must not find a second authority (#134).
    internal static void OneAuthority(HttpField[] headers, in RequestHead head)
    {
        if (head.Target[0] is '/' or '*') return;
        for (int i = 0; i < headers.Length; i++)
            if (headers[i].Name == "host") headers[i] = new("host", head.Authority);
    }
}
