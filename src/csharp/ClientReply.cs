using System;
using System.Collections.Generic;
using System.IO;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

/// <summary>A reply whose head has arrived and whose content is still on its connection. Copy the
/// content once, or dispose the reply to give it up. Until then it keeps its place in the pool,
/// but never longer than the exchange timeout, even if it is forgotten.</summary>
public sealed class ClientReply : IAsyncDisposable
{
    readonly Exchange exchange;

    ClientReply(Exchange exchange, ClientHead head)
    {
        this.exchange = exchange;
        StatusCode = head.StatusCode;
        Headers = head.Headers;
        ContentLength = head.Length;
        HasContent = head.HasContent;
        Uploading = head.Uploading;
    }

    public int StatusCode { get; }
    public IReadOnlyList<HttpField> Headers { get; }
    /// <summary>The length that frames the content, zero without content, or null if only its end will tell.</summary>
    public long? ContentLength { get; }
    /// <summary>False for a reply that cannot have content, and for one of length zero.</summary>
    public bool HasContent { get; }

    // The upload still ran when the head arrived, and it goes on.
    internal bool Uploading { get; }
    // Ends with the exchange, however that goes.
    internal Task Completion => exchange.Running;

    /// <summary>Write the content to a stream of the caller, as it arrives. It is complete
    /// only when this returns. A failure can leave a prefix.</summary>
    public async ValueTask CopyToAsync(Stream destination)
    {
        ArgumentNullException.ThrowIfNull(destination);
        exchange.Attach(destination);
        await exchange.Running;
    }

    public ValueTask DisposeAsync() => exchange.EndAsync();

    // The pool call runs as it always does. Its destination waits for the
    // caller's, so the exchange owns the connection and its deadline throughout.
    internal static async ValueTask<ClientReply> OpenAsync(ClientPool pool, ClientRequest request, CancellationToken cancellationToken)
    {
        var exchange = new Exchange(cancellationToken);
        exchange.Start(pool, request);
        await Task.WhenAny(exchange.Head, exchange.Running);
        if (exchange.Head.IsCompletedSuccessfully) return new(exchange, await exchange.Head);
        try { await exchange.Running; }
        finally { await exchange.EndAsync(); }
        throw new InvalidOperationException("A reply without a head");
    }

    sealed class Exchange : Stream
    {
        readonly CancellationTokenSource stop;
        readonly TaskCompletionSource<ClientHead> head = new(TaskCreationOptions.RunContinuationsAsynchronously);
        readonly TaskCompletionSource<Stream> target = new(TaskCreationOptions.RunContinuationsAsynchronously);
        int ended;
        volatile bool content = true;

        internal Exchange(CancellationToken cancellation) => stop = CancellationTokenSource.CreateLinkedTokenSource(cancellation);

        internal Task<ClientHead> Head => head.Task;
        internal Task Running { get; private set; } = Task.CompletedTask;

        internal void Start(ClientPool pool, ClientRequest request) =>
            Running = pool.DownloadAsync(request with { OnHead = Arrived }, this, stop.Token).AsTask();

        void Arrived(ClientHead value)
        {
            content = value.HasContent;
            head.TrySetResult(value);
        }

        internal void Attach(Stream destination)
        {
            if (Volatile.Read(ref ended) != 0) throw new ObjectDisposedException(nameof(ClientReply));
            if (!target.TrySetResult(destination)) throw new InvalidOperationException("The content was already copied");
        }

        internal async ValueTask EndAsync()
        {
            // Without content the exchange is about to end by itself, and its connection is good.
            if (Interlocked.Exchange(ref ended, 1) == 0 && !Running.IsCompleted && content) stop.Cancel();
            try { await Running; }
            catch (Exception) { } // Whoever copied the content has the error.
            stop.Dispose();
        }

        // The token is the exchange's, with its deadline.
        public override async ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken cancellation = default)
        {
            var destination = target.Task.IsCompleted ? await target.Task : await target.Task.WaitAsync(cancellation);
            await destination.WriteAsync(bytes, cancellation);
        }

        public override bool CanRead => false;
        public override bool CanSeek => false;
        public override bool CanWrite => true;
        public override long Length => throw new NotSupportedException();
        public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
        public override void Flush() => throw new NotSupportedException();
        public override int Read(byte[] buffer, int offset, int count) => throw new NotSupportedException();
        public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
        public override void SetLength(long value) => throw new NotSupportedException();
        public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();
    }
}

internal readonly record struct ClientHead(int StatusCode, IReadOnlyList<HttpField> Headers, long? Length, bool HasContent, bool Uploading);
