using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.CompilerServices;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

/// <summary>One callback owns the decoded request until it returns. Await each operation.</summary>
public sealed class HttpRequestBody
{
    readonly Lock gate = new();
    Wire? owner;
    bool reading;
    HttpField[]? trailers;
    volatile ReadFailure? failure;
    internal bool Failed => failure != null;
    TaskCompletionSource? pending;
    // An interim reply may be cut short. Nothing can follow it.
    bool cut;
    // The client still waits for 100 Continue.
    internal bool Grant { get; set; }

    internal HttpRequestBody(Wire wire)
    {
        owner = wire;
        ContentLength = wire.RequestLength;
        trailers = wire.RequestTrailers;
    }

    // The handler has retired its lease. Preserve the original length even
    // when the new owner starts partway through a fixed-size upload.
    internal HttpRequestBody(Wire wire, HttpRequestBody previous) : this(wire) =>
        ContentLength = previous.ContentLength;

    /// <summary>The declared length, zero for no body, or null for chunked framing.</summary>
    public int? ContentLength { get; }
    /// <summary>True only after consuming all framing, including any trailer section.</summary>
    public bool IsComplete => trailers != null;
    public IReadOnlyList<HttpField> Trailers => trailers ??
        throw new InvalidOperationException("Read or drain the complete request before accessing trailers.");

    /// <summary>Read into a nonempty destination. Zero means the verified end of this request.
    /// Await each returned ValueTask once before issuing another read.</summary>
    public ValueTask<int> ReadAsync(Memory<byte> destination)
    {
        if (destination.IsEmpty) throw new ArgumentException("Expected a nonempty destination.", nameof(destination));
        return ConsumeAsync(destination, false);
    }

    /// <summary>Validate and discard the remaining content under the body deadline.</summary>
    public async ValueTask DrainAsync() => await ConsumeAsync(default, true);

    internal sealed class ReadFailure(int status, Exception cause) : IOException("Request read failed.", cause)
    {
        internal int Status => status;
    }

    // One handler owns this operation. Reuse its async state after GetResult,
    // including on the path where a refill suspends for every block (#56).
    async ValueTask<int> ConsumeAsync(Memory<byte> destination, bool discard)
    {
        Wire wire;
        lock (gate)
        {
            wire = owner ?? throw new ObjectDisposedException(nameof(HttpRequestBody));
            if (reading) throw new InvalidOperationException("Overlapping request reads.");
            if (failure != null) throw failure;
            if (IsComplete) return 0;
            reading = true;
        }

        try
        {
            await GrantAsync(wire);
            int n = await wire.ReadRequestAsync(destination, discard);
            trailers = wire.RequestTrailers;
            return n;
        }
        catch (Exception error)
        {
            // A handler may catch a read error. It cannot override that
            // error with a success response or retry from a damaged cursor.
            int status = error switch
            {
                Wire.Rejection rejection => rejection.Status,
                EndOfStreamException or InvalidDataException => 400,
                _ => 500
            };
            failure = new ReadFailure(status, error);
            if (error is OperationCanceledException) throw;
            throw failure;
        }
        finally
        {
            lock (gate)
            {
                reading = false;
                pending?.TrySetResult();
            }
        }
    }

    internal ValueTask GrantAsync(Wire wire)
    {
        if (!Grant) return default;
        Grant = false;
        return wire.GrantAsync();
    }

    // For Proxy, which never writes twice at a time.
    internal ValueTask GrantAsync() => owner is { } wire && !IsComplete ? GrantAsync(wire) : default;

    // For Proxy. Wait until the next read has something to look at.
    internal async ValueTask WaitAsync(CancellationToken cancellation)
    {
        if (owner is { } wire && !IsComplete) await wire.WaitInputAsync(cancellation);
    }

    // For Proxy, until the handler returns.
    internal Stream? Peer => owner?.Peer;

    // For Proxy. Nobody is left to answer, so the server sends nothing.
    internal void Cut() => cut = true;

    // For Proxy. A whole interim head, before the handler returns.
    internal async ValueTask InterimAsync(ReadOnlyMemory<byte> head, CancellationToken cancellation)
    {
        if (owner is not { } wire) return;
        cut = true;
        await wire.InterimAsync(head, cancellation);
        cut = false;
    }

    internal async ValueTask EndAsync(Wire wire, CancellationTokenSource lifetime, bool writing = false)
    {
        Task? join = null;
        lock (gate)
        {
            owner = null;
            if (reading)
            {
                pending = new(TaskCreationOptions.RunContinuationsAsynchronously);
                join = pending.Task;
            }
        }
        if (join != null || writing || cut)
        {
            // Never return the pooled input to another connection while
            // an abandoned read can still write into it.
            if (!lifetime.IsCancellationRequested) wire.Settle(cut ? ExchangeOutcome.TransportFailed : ExchangeOutcome.ApplicationFailed);
            try { lifetime.Cancel(); }
            finally { if (join != null) await join; }
        }
        lifetime.Token.ThrowIfCancellationRequested();
        if (failure != null) throw failure;
    }
}
