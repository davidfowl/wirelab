using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

/// <summary>Sequential writer for one streaming response. Await each write before starting the next.</summary>
public sealed class HttpResponseBody
{
    readonly Lock gate = new();
    readonly CancellationToken token;
    readonly bool chunked;
    Stream? transport;
    int? remaining;
    Wire.ResponseBuffer buffer;
    bool busy, failed;
    TaskCompletionSource? pending;

    internal HttpResponseBody(Stream transport, CancellationToken token, int? length, bool chunked)
    {
        this.transport = transport;
        this.token = token;
        this.chunked = chunked;
        remaining = length;
    }

    /// <summary>Borrow bytes until the transport write completes.</summary>
    public ValueTask WriteAsync(ReadOnlyMemory<byte> bytes) => SendAsync(bytes, bytes.Length, null);

    /// <summary>Fill one cleared segment directly and await delivery to the transport.</summary>
    public ValueTask WriteAsync(int length, ResponseBodyWriter writer)
    {
        ArgumentNullException.ThrowIfNull(writer);
        ArgumentOutOfRangeException.ThrowIfNegative(length);
        return SendAsync(default, length, writer);
    }

    // RFC 9112 §§6.3 and 8. Only debit a segment that fits completely.
    // The transport result gates the update. See lean/StreamLength.lean.
    static int Debit(int remaining, int length) => length > remaining ? -1 : remaining - length;

    async ValueTask SendAsync(ReadOnlyMemory<byte> bytes, int length, ResponseBodyWriter? writer)
    {
        Stream destination;
        int? next;
        lock (gate)
        {
            destination = transport ?? throw new ObjectDisposedException(nameof(HttpResponseBody));
            next = remaining is int left ? Debit(left, length) : null;
            if (busy || failed || next < 0)
            {
                failed = true;
                throw new InvalidOperationException("Overlapping, failed or oversized response write");
            }
            busy = true;
        }

        bool success = false;
        try
        {
            token.ThrowIfCancellationRequested();
            // RFC 9112 §7.1. Only successful producer completion emits a zero
            // chunk. An empty application write must leave the stream open.
            if (length != 0)
            {
                if (chunked)
                {
                    buffer.Number(length, 'x');
                    buffer.Append("\r\n"u8);
                }
                if (writer != null)
                {
                    buffer.Fill(length, writer);
                    if (chunked) buffer.Append("\r\n"u8);
                    await destination.WriteAsync(buffer.Written, token);
                }
                else if (chunked)
                {
                    await destination.WriteAsync(buffer.Written, token);
                    await destination.WriteAsync(bytes, token);
                    await destination.WriteAsync(buffer.Written[^2..], token);
                }
                else await destination.WriteAsync(bytes, token);
                buffer.Reset();
            }
            success = true;
        }
        finally
        {
            lock (gate)
            {
                if (success) remaining = next;
                else failed = true;
                busy = false;
                pending?.TrySetResult();
            }
        }
    }

    internal async ValueTask ProduceAsync(AsyncResponseBodyWriter produce)
    {
        try
        {
            var operation = produce(this, token);
            if (operation.IsCompletedSuccessfully) operation.GetAwaiter().GetResult();
            else await operation.AsTask().WaitAsync(token);
            token.ThrowIfCancellationRequested();
        }
        catch (Exception error) when (error is not IOException and not OperationCanceledException)
        {
            // The head has already reached the transport. Never write a new status.
            throw new IOException("Response producer failed after commitment", error);
        }
        finally
        {
            // A producer might return without awaiting its write. Invalidate
            // the writer first, then wait for the final buffer lease to end.
            Task? drain = null;
            lock (gate)
            {
                transport = null;
                if (busy)
                {
                    failed = true;
                    pending = new(TaskCreationOptions.RunContinuationsAsynchronously);
                    drain = pending.Task;
                }
            }
            if (drain != null) await drain;
            buffer.Dispose();
        }
        if (failed || remaining > 0) throw new IOException("Incomplete streaming response");
    }
}
