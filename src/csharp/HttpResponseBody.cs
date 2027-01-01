using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.CompilerServices;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

// A timer wakes cooperative I/O. Its callback can run late, and a stream
// can return success after cancellation. Check the same monotonic deadline
// at both ends of every write, including the final one (RFC 9112 §§8, 9.5).
internal readonly struct ResponseDeadline
{
    readonly long start;
    readonly TimeSpan limit;
    readonly TimeProvider clock;
    internal CancellationToken Token { get; }

    internal ResponseDeadline(CancellationTokenSource lifetime, TimeSpan limit, TimeProvider clock)
    {
        this.clock = clock;
        start = clock.GetTimestamp();
        this.limit = limit;
        Token = lifetime.Token;
        Token.ThrowIfCancellationRequested();
        lifetime.CancelAfter(limit);
    }

    // Both directions use an absolute deadline selected at duplex transfer.
    internal ResponseDeadline(CancellationToken token, long origin, TimeSpan budget, TimeProvider clock)
    {
        this.clock = clock;
        start = origin;
        limit = budget;
        Token = token;
    }

    internal bool Expired => clock.GetElapsedTime(start) >= limit;

    internal void Check()
    {
        Token.ThrowIfCancellationRequested();
        if (Expired)
            throw new OperationCanceledException("Response write deadline elapsed", Token);
    }

    // #436. A reply that went out in full is not cut if its time ends just then,
    // so tell `last` before the second check.
    internal async ValueTask WriteAsync(Stream destination, ReadOnlyMemory<byte> bytes, Wire? last = null)
    {
        Check();
        await destination.WriteAsync(bytes, Token);
        last?.HandedOver();
        Check();
    }

    internal async ValueTask WriteBeforeFileAsync(WatchedStream destination, ReadOnlyMemory<byte> head)
    {
        Check();
        await destination.WriteBeforeFileAsync(head, Token);
        Check();
    }

    internal async ValueTask WriteAsync(WatchedStream destination, ReadOnlyMemory<byte> head, ReadOnlyMemory<byte> body, Wire? last)
    {
        Check();
        await destination.WriteAsync(head, body, Token);
        last?.HandedOver();
        Check();
    }
}

/// <summary>Sequential writer for one streaming response. Await each write before starting the next.</summary>
public sealed class HttpResponseBody
{
    readonly Lock gate = new();
    readonly ResponseDeadline deadline;
    readonly bool chunked;
    Stream? transport;
    HttpRequestBody? upload;
    long? remaining;
    Wire.ResponseBuffer buffer;
    bool busy, failed, broken;
    TaskCompletionSource? pending;

    internal HttpResponseBody(Stream transport, ResponseDeadline deadline, long? length, bool chunked)
    {
        this.transport = transport;
        this.deadline = deadline;
        this.chunked = chunked;
        remaining = length;
    }

    /// <summary>Borrow bytes until the transport write completes.</summary>
    public ValueTask WriteAsync(ReadOnlyMemory<byte> bytes) => SendAsync(bytes, bytes.Length, null);

    /// <summary>Cancel a borrowed write independently of the upload. Cancellation
    /// fails the response. Await completion before releasing the memory, even
    /// after signalling cancellation. The transport must cooperate.</summary>
    public ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken cancellationToken) =>
        SendAsync(bytes, bytes.Length, null, cancellationToken: cancellationToken);

    /// <summary>Fill one cleared segment directly and await delivery to the transport.</summary>
    public ValueTask WriteAsync(int length, ResponseBodyWriter writer)
    {
        ArgumentNullException.ThrowIfNull(writer);
        ArgumentOutOfRangeException.ThrowIfNegative(length);
        return SendAsync(default, length, writer);
    }

    /// <summary>Flush through the transport before waiting for more request data.
    /// As with a write, await completion before starting another output operation.</summary>
    public ValueTask FlushAsync() => SendAsync(default, 0, null, flush: true);

    // RFC 9112 §§6.3 and 8. Only debit a segment that fits completely.
    // The transport result gates the update. See lean/StreamLength.lean.
    static long Debit(long remaining, long length) => length > remaining ? -1 : remaining - length;

    // #215. Only the transport gets the linked token. Keep the original
    // deadline token for elapsed-time exceptions, even with a delayed timer
    // callback. ProduceAsync uses its identity to distinguish a timeout
    // from an application cancelling its own write (#168).
    async ValueTask WriteLinkedAsync(Stream destination, ReadOnlyMemory<byte> bytes, CancellationToken token)
    {
        deadline.Check();
        token.ThrowIfCancellationRequested();
        await destination.WriteAsync(bytes, token);
        last?.HandedOver();
        deadline.Check();
        token.ThrowIfCancellationRequested();
    }

    // #436. A write failed, as when a proxy's own time limit cancelled it, and
    // the client is owed the rest.
    bool cut;
    // Who to tell. `last` is only set for the last segment of a known length.
    Wire? owner, last;

    ValueTask WriteSegmentAsync(Stream destination, ReadOnlyMemory<byte> bytes, CancellationTokenSource? link) =>
        link == null ? deadline.WriteAsync(destination, bytes, last) : WriteLinkedAsync(destination, bytes, link.Token);

    // The writer permits one operation at a time. A caller must consume each
    // ValueTask once. Reuse the suspended frame on GetResult, after the
    // transport has released the chunk and the linked token is disposed.
    async ValueTask SendAsync(ReadOnlyMemory<byte> bytes, int length, ResponseBodyWriter? writer,
        bool flush = false, CancellationToken cancellationToken = default)
    {
        Stream destination;
        long? next;
        lock (gate)
        {
            destination = transport ?? throw new ObjectDisposedException(nameof(HttpResponseBody));
            // #58. A read failure retires permission for new operations.
            // A write already admitted in the other direction can still finish.
            if (upload?.Failed == true) throw new IOException("Request body read failed");
            next = remaining is long left ? Debit(left, length) : null;
            if (busy || failed || next < 0)
            {
                failed = true;
                throw new InvalidOperationException("Overlapping, failed or oversized response write");
            }
            busy = true;
            last = next == 0 ? owner : null;
        }

        bool success = false, sending = false;
        try
        {
            // A cancelled chunk may be partly visible (RFC 9112 §§7.1, 8).
            // Cover header, data and suffix with one token. Join the actual
            // transport operation before clearing busy or returning its buffer.
            using var link = cancellationToken.CanBeCanceled && cancellationToken != deadline.Token
                ? CancellationTokenSource.CreateLinkedTokenSource(deadline.Token, cancellationToken)
                : null;
            deadline.Check();
            link?.Token.ThrowIfCancellationRequested();
            // RFC 9112 §7.1. Only successful producer completion emits a zero
            // chunk. An empty application write must leave the stream open.
            if (flush)
            {
                sending = true;
                await destination.FlushAsync(deadline.Token);
                deadline.Check();
            }
            else if (length != 0)
            {
                if (chunked) buffer.StartChunk(length, borrowed: writer == null);
                if (writer != null)
                {
                    buffer.Fill(length, writer, chunked);
                    if (chunked) buffer.Append("\r\n"u8);
                    sending = true;
                    await WriteSegmentAsync(destination, buffer.Written, link);
                }
                else if (chunked)
                {
                    sending = true;
                    await WriteSegmentAsync(destination, buffer.Written, link);
                    await WriteSegmentAsync(destination, bytes, link);
                    await WriteSegmentAsync(destination, buffer.Written[^2..], link);
                }
                else
                {
                    sending = true;
                    await WriteSegmentAsync(destination, bytes, link);
                }
                buffer.Reset();
            }
            success = true;
        }
        finally
        {
            lock (gate)
            {
                if (success) remaining = next;
                else
                {
                    failed = true;
                    broken |= sending;
                    cut |= sending && owner!.Replying;
                }
                busy = false;
                pending?.TrySetResult();
            }
        }
    }

    internal async ValueTask ProduceAsync(HttpResponse response, Wire wire,
        CancellationTokenSource lifetime, HttpRequestBody? input = null)
    {
        owner = wire;
        bool producerCancelled = false;
        bool expired = false;
        try
        {
            deadline.Check();
            var token = deadline.Token;
            upload = input;
            var operation = input == null ? response.Producer!(this, token)
                : response.DuplexWriter!(input, this, token);
            if (operation.IsCompletedSuccessfully) operation.GetAwaiter().GetResult();
            else
            {
                var task = operation.AsTask();
                // A producer can retain the upload even after its writer
                // is invalidated. The reservation follows the original task.
                wire.PendingApplication = task;
                await task.WaitAsync(token);
                wire.PendingApplication = null;
            }
            deadline.Check();
        }
        catch (OperationCanceledException error) when (input == null &&
            !deadline.Token.IsCancellationRequested)
        {
            // The producer can throw with the live response token. Check()
            // uses that same token when the clock beats the timer callback.
            // Sample before joining a pending write, then rethrow unchanged.
            expired = error.CancellationToken == deadline.Token && deadline.Expired;
            producerCancelled = true;
            throw;
        }
        catch (Exception error) when (error is not OperationCanceledException && !(error is IOException && broken))
        {
            // The head has already reached the transport. Never write a new status.
            // A deadline that already expired is the cause, not its consequence.
            const string message = "Response producer failed after commitment";
            if (input == null) throw wire.CallbackFailure(deadline, message, error);
            // Duplex retains its shared upload and response failure policy.
            throw deadline.Token.IsCancellationRequested ? new IOException(message, error) : new ApplicationFailure(message, error);
        }
        finally
        {
            // A producer might return without awaiting its write. Invalidate
            // the writer first, then wait for the final buffer lease to end.
            Task? drain = null;
            lock (gate)
            {
                transport = null;
                upload = null;
                if (busy)
                {
                    failed = true;
                    pending = new(TaskCreationOptions.RunContinuationsAsynchronously);
                    drain = pending.Task;
                }
            }
            try
            {
                if (input != null)
                {
                    // Retire both directions before releasing their pooled buffers.
                    await input.EndAsync(wire, lifetime, writing: drain != null);
                }
            }
            finally
            {
                if (drain != null) await drain;
                wire.CutReply |= cut;
                buffer.Dispose();
                if (producerCancelled)
                    wire.Settle(expired ? ExchangeOutcome.ResponseTimeout : ExchangeOutcome.ApplicationFailed);
            }
        }
        // A normal producer return with a write still in flight broke the
        // contract before the drain. A later transport failure cannot change
        // that outcome. Earlier exceptions propagate through the finally.
        if (pending != null)
            throw new ApplicationFailure("Response producer abandoned a write");
        if (failed || remaining > 0)
            throw broken ? new IOException("Incomplete streaming response") : new ApplicationFailure("Incomplete streaming response");
    }
}
