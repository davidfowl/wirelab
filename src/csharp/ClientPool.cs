using System;
using System.Collections.Generic;
using System.IO;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

public sealed record ClientPoolOptions
{
    /// <summary>Open connections, counting those being opened or closed (RFC 9112 §9.4).</summary>
    public int MaxConnections { get; init; } = 8;
    /// <summary>Close a connection unused for this long. Choose less than the origin allows,
    /// so that it seldom closes one just as a request leaves.</summary>
    public TimeSpan IdleTimeout { get; init; } = TimeSpan.FromSeconds(5);
    /// <summary>How long a request waits for a place at the maximum. Zero never waits.</summary>
    public TimeSpan WaitTimeout { get; init; } = TimeSpan.FromSeconds(10);
    /// <summary>When to cancel the token given to the open function.</summary>
    public TimeSpan ConnectTimeout { get; init; } = TimeSpan.FromSeconds(10);
    /// <summary>Off by default. Send a request a second time, on a new connection, if the origin ended a
    /// connection that had served before without a byte of a reply. Only for GET, HEAD, OPTIONS, TRACE,
    /// PUT and DELETE (RFC 9110 §9.2.2), and never with an <see cref="ClientUpload"/>. Turn it on only
    /// if the origin really treats these methods as idempotent. Both tries share one exchange timeout.</summary>
    public bool SendIdempotentAgain { get; init; }
    /// <summary>Applies to every connection. Its exchange timeout starts after the wait and the connect.</summary>
    public ClientOptions Connection { get; init; } = new();
}

/// <summary>A bounded set of connections to one origin. Any number of callers may send at once.
/// A request is sent at most once, unless <see cref="ClientPoolOptions.SendIdempotentAgain"/> is on.</summary>
public sealed class ClientPool : IAsyncDisposable
{
    internal sealed class Held(ClientConnection connection, bool checkable)
    {
        public readonly ClientConnection Connection = connection;
        // Only a NetworkStream can show what a peer did while idle.
        public readonly bool Checkable = checkable;
        public bool Answered;
        public long Since;
    }

    readonly string authority;
    readonly Func<CancellationToken, ValueTask<Stream>> open;
    readonly ClientPoolOptions options;
    readonly Lock gate = new();
    // Oldest first. A place is a connection, idle or not, or the right to open
    // one. Waiters exist only while every place is taken and none is idle.
    readonly List<Held> idle = [];
    readonly LinkedList<TaskCompletionSource<Held?>> waiters = [];
    readonly TaskCompletionSource drained = new(TaskCreationOptions.RunContinuationsAsynchronously);
    readonly Timer sweeper;
    // For ClientHosts. Every open connection also has a place here, idle or not.
    readonly ClientPlaces? shared;
    int places;
    bool sweeping, closed;

    /// <summary>The pool owns each stream that <paramref name="open"/> returns. Create a
    /// NetworkStream with ownsSocket: true, or its socket stays open. The function
    /// must honor its token, since a request keeps its place until the function returns.</summary>
    public ClientPool(string authority, Func<CancellationToken, ValueTask<Stream>> open, ClientPoolOptions? options = null)
        : this(authority, open, options, null) { }

    internal ClientPool(string authority, Func<CancellationToken, ValueTask<Stream>> open, ClientPoolOptions? options, ClientPlaces? shared)
    {
        this.shared = shared;
        ArgumentNullException.ThrowIfNull(open);
        this.options = options ?? new();
        if (this.options.MaxConnections < 1 ||
            this.options.IdleTimeout.TotalMilliseconds is < 0 or > int.MaxValue ||
            this.options.WaitTimeout.TotalMilliseconds is < 0 or > int.MaxValue ||
            this.options.ConnectTimeout.TotalMilliseconds is < 1 or > int.MaxValue)
            throw new ArgumentOutOfRangeException(nameof(options));
        // Report a bad authority or bad client options here, not on every send.
        _ = new ClientConnection(Stream.Null, authority, this.options.Connection);
        this.authority = authority;
        this.open = open;
        sweeper = new(static pool => ((ClientPool)pool!).Sweep(), this, Timeout.Infinite, Timeout.Infinite);
    }

    /// <summary>Send one request and return its complete response. Every failure is an
    /// <see cref="IClientFailure"/> that says why, and whether the origin may have the request.</summary>
    /// <remarks>An upload is read once, and only after the request has a connection.</remarks>
    public ValueTask<ClientResponse> SendAsync(ClientRequest request, CancellationToken cancellationToken = default) =>
        SendCoreAsync(request, null, cancellationToken);

    /// <summary>Send one request and write the content of its response to a stream of the caller, as
    /// <see cref="ClientConnection.DownloadAsync"/> does. The connection stays in use until the
    /// whole response was written, so a slow destination keeps its place.</summary>
    public ValueTask<ClientResponse> DownloadAsync(ClientRequest request, Stream destination, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(destination);
        if (!destination.CanWrite) throw new ArgumentException("Expected a writable destination", nameof(destination));
        return SendCoreAsync(request, destination, cancellationToken);
    }

    /// <summary>Send one request and return as soon as the head of its final reply is here. The reply
    /// keeps its connection until its content was copied or it is disposed. Every failure before
    /// the head is an <see cref="IClientFailure"/>, as for <see cref="SendAsync"/>.</summary>
    public ValueTask<ClientReply> OpenAsync(ClientRequest request, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        return ClientReply.OpenAsync(this, request, cancellationToken);
    }

    async ValueTask<ClientResponse> SendCoreAsync(ClientRequest request, Stream? destination, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(request);
        long asked = Environment.TickCount64;
        var held = await TakeAsync(cancellationToken);
        bool counted = held != null; // Whether this request has a shared place as well.
        long start = 0;
        Exception? first = null; // Why it is sent again.
        // This request now owns one place. Every way out gives it back.
        try
        {
            if (held != null && Expired(held))
            {
                await CloseAsync(held);
                held = null;
            }
            while (true)
            {
                if (held == null && !counted && shared != null)
                {
                    var left = options.WaitTimeout.TotalMilliseconds - (Environment.TickCount64 - asked);
                    held = await shared.TakeAsync(this, TimeSpan.FromMilliseconds(Math.Max(0, left)), cancellationToken);
                    counted = true;
                    continue;
                }
                if (held == null)
                {
                    try { held = await OpenAsync(cancellationToken, first == null ? null : Left(start)); }
                    // The first try may have reached the origin, so it decides what the caller learns.
                    catch (ClientCanceledException error) when (first != null) { throw new ClientCanceledException(true, error, cancellationToken); }
                    catch (ClientException) when (first != null) { throw first; }
                }
                if (first == null) start = Environment.TickCount64;
                else held.Connection.Limit = Left(start);
                try
                {
                    var response = destination == null
                        ? await held.Connection.SendAsync(request, cancellationToken)
                        : await held.Connection.DownloadAsync(request, destination, cancellationToken);
                    held.Answered = true;
                    held.Connection.Limit = null;
                    return response;
                }
                // Only a reused connection can refuse this way, so the loop
                // ends with the new one. It has already closed its transport.
                catch (Exception) when (held.Connection.Unsent) { held = null; }
                catch (Exception error) when (first == null && MayRepeat(held, request) && Left(start) > TimeSpan.Zero)
                {
                    // It has closed its transport, and this request keeps the place.
                    first = Failure(held.Connection, error, cancellationToken);
                    held = null;
                }
                catch (Exception error)
                {
                    if (first == null || held.Connection.Offered) throw Failure(held.Connection, error, cancellationToken);
                    if (cancellationToken.IsCancellationRequested) throw new ClientCanceledException(true, error, cancellationToken);
                    throw first;
                }
            }
        }
        finally { await ReturnAsync(held, counted); }
    }

    /// <summary>Refuse new and waiting requests, close idle connections and wait for
    /// running requests to end. No connection is open afterwards.</summary>
    public async ValueTask DisposeAsync()
    {
        Held[] unused = [];
        lock (gate)
        {
            if (!closed)
            {
                closed = true;
                sweeper.Dispose();
                unused = [.. idle];
                idle.Clear();
                foreach (var waiter in waiters) waiter.SetException(Refusal());
                waiters.Clear();
                if (places == 0) drained.SetResult();
            }
        }
        await RetireAsync(unused);
        await drained.Task;
    }

    static ClientPoolClosedException Refusal() => new();

    // The connection knows whether it offered a byte and who is to blame. The
    // type of the exception cannot tell.
    static Exception Failure(ClientConnection connection, Exception error, CancellationToken cancellationToken)
    {
        bool sent = connection.Offered;
        var reason = connection.Failure ?? ClientFailureReason.Refused;
        if (reason == ClientFailureReason.Canceled || !sent && cancellationToken.IsCancellationRequested)
            return new ClientCanceledException(sent, error, cancellationToken);
        return new ClientException(reason, sent, error);
    }

    // RFC 9112 §9.3.1 and RFC 9110 §9.2.2. The origin may close an idle connection just as
    // a request arrives. On one that never served, or after any byte, it is something else.
    bool MayRepeat(Held held, ClientRequest request) =>
        options.SendIdempotentAgain && held.Answered && request.Upload == null &&
        held.Connection is { Offered: true, Heard: false, Failure: ClientFailureReason.Ended } &&
        request.Method is "GET" or "HEAD" or "OPTIONS" or "TRACE" or "PUT" or "DELETE";

    TimeSpan Left(long start) => TimeSpan.FromMilliseconds(Math.Max(0,
        options.Connection.ExchangeTimeout.TotalMilliseconds - (Environment.TickCount64 - start)));

    bool Expired(Held held) => Environment.TickCount64 - held.Since >= options.IdleTimeout.TotalMilliseconds;

    // The result is an idle connection, or null for the right to open one.
    async ValueTask<Held?> TakeAsync(CancellationToken cancellationToken)
    {
        if (cancellationToken.IsCancellationRequested) throw new ClientCanceledException(false, null, cancellationToken);
        LinkedListNode<TaskCompletionSource<Held?>> waiter;
        lock (gate)
        {
            if (closed) throw Refusal();
            if (idle.Count > 0)
            {
                var last = idle[^1];
                idle.RemoveAt(idle.Count - 1);
                return last;
            }
            if (places < options.MaxConnections)
            {
                places++;
                return null;
            }
            waiter = waiters.AddLast(new TaskCompletionSource<Held?>(TaskCreationOptions.RunContinuationsAsynchronously));
        }
        try { return await waiter.Value.Task.WaitAsync(options.WaitTimeout, cancellationToken); }
        catch (Exception error) when (error is TimeoutException or OperationCanceledException)
        {
            lock (gate)
            {
                if (waiter.List != null)
                {
                    waiters.Remove(waiter);
                    if (error is TimeoutException) throw new ClientPoolFullException();
                    throw new ClientCanceledException(false, error, cancellationToken);
                }
            }
        }
        // The answer came as the wait ended. A place has to be accepted, or it
        // is lost. A canceled caller gives it back before anything is sent.
        return await waiter.Value.Task;
    }

    async ValueTask<Held> OpenAsync(CancellationToken cancellationToken, TimeSpan? left)
    {
        if (cancellationToken.IsCancellationRequested) throw new ClientCanceledException(false, null, cancellationToken);
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeout.CancelAfter(left is { } rest && rest < options.ConnectTimeout ? rest : options.ConnectTimeout);
        Stream? stream = null;
        try
        {
            stream = await open(timeout.Token);
            timeout.Token.ThrowIfCancellationRequested();
            return new(new(stream, authority, options.Connection), stream is NetworkStream);
        }
        catch (Exception error)
        {
            if (stream != null)
            {
                try { await stream.DisposeAsync(); }
                catch (Exception) { } // The first error is the one to report.
            }
            if (error is OperationCanceledException && cancellationToken.IsCancellationRequested)
                throw new ClientCanceledException(false, error, cancellationToken);
            throw new ClientException(ClientFailureReason.Unopened, false, error);
        }
    }

    // RFC 9112 §9.3. The client decides whether its connection can send again.
    // It skips the unread check on a first use, so keep only one that answered.
    async ValueTask ReturnAsync(Held? held, bool counted)
    {
        if (held is { Answered: true, Checkable: true, Connection.CanSend: true })
        {
            held.Since = Environment.TickCount64;
            // A request for another host may have waited longer than any of ours.
            if (shared is { Wanted: true })
            {
                if (shared.Offer(this, held)) { Release(false); return; }
            }
            else if (Keep(held))
            {
                // Someone may have begun to wait just now, before it could see this one.
                if (shared is { Wanted: true }) shared.Evict();
                return;
            }
        }
        if (held != null) await CloseAsync(held);
        Release(counted);
    }

    bool Keep(Held held)
    {
        lock (gate)
        {
            if (GrantLocked(held)) return true;
            if (closed) return false;
            idle.Add(held);
            ScheduleLocked();
            return true;
        }
    }

    // When the connection that was used least recently became idle.
    internal long? Oldest { get { lock (gate) return idle.Count == 0 ? null : idle[0].Since; } }

    internal bool Empty { get { lock (gate) return places == 0; } }

    internal void Evict()
    {
        Held oldest;
        lock (gate)
        {
            if (idle.Count == 0) return;
            oldest = idle[0];
            idle.RemoveAt(0);
        }
        _ = RetireAsync([oldest]);
    }

    // Only after the transport has closed. Otherwise the next one could exceed the maximum.
    void Release(bool counted)
    {
        if (counted) shared?.Give();
        lock (gate)
        {
            if (GrantLocked(null) || --places != 0) return;
            if (closed) drained.SetResult();
        }
        shared?.Emptied(this);
    }

    bool GrantLocked(Held? held)
    {
        if (waiters.First is not { } waiter) return false;
        waiters.Remove(waiter);
        waiter.Value.SetResult(held);
        return true;
    }

    // One pending timer serves the whole list. It never fires later than the
    // oldest connection expires, and reuse does not have to move it.
    void ScheduleLocked()
    {
        if (sweeping || idle.Count == 0) return;
        sweeping = true;
        var left = options.IdleTimeout.TotalMilliseconds - (Environment.TickCount64 - idle[0].Since);
        sweeper.Change((long)Math.Max(1, Math.Ceiling(left)), Timeout.Infinite);
    }

    void Sweep()
    {
        Held[] expired;
        lock (gate)
        {
            if (closed) return;
            int count = 0;
            while (count < idle.Count && Expired(idle[count])) count++;
            expired = [.. idle[..count]];
            idle.RemoveRange(0, count);
            sweeping = false;
            ScheduleLocked();
        }
        _ = RetireAsync(expired);
    }

    async Task RetireAsync(Held[] connections)
    {
        foreach (var held in connections)
        {
            await CloseAsync(held);
            Release(true);
        }
    }

    // No request is left to receive a cleanup error, and the place must come back.
    static async ValueTask CloseAsync(Held held)
    {
        try { await held.Connection.DisposeAsync(); }
        catch (Exception) { }
    }
}
