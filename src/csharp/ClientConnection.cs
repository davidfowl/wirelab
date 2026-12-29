using System;
using System.Collections.Generic;
using System.IO;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

public sealed record ClientOptions
{
    public TimeSpan ExchangeTimeout { get; init; } = TimeSpan.FromSeconds(30);
    public TimeSpan ContinueTimeout { get; init; } = TimeSpan.FromSeconds(1);
    public int MaxPipelineRequests { get; init; } = 16;
    public int MaxInterim { get; init; } = 16;
    /// <summary>Accept a closing 2xx CONNECT from a known proxy. HTTP reuse stays forbidden.</summary>
    public bool AllowConnectClose { get; init; }
    /// <summary>The most content to send in one request. The default is 16 MiB. Raise it, to
    /// at most 1 PiB, for an Upload. A Body in memory stays at 16 MiB or less.</summary>
    public long MaxRequestBodyBytes { get; init; } = Limits.BodyBytes;
    /// <summary>The most decoded content to take in one reply. The default is 16 MiB. Raise it, to
    /// at most 1 PiB, for a reply that goes to a stream. A reply in memory stays at 16 MiB or
    /// less. ExchangeTimeout covers the whole exchange, so a long transfer needs more of it too.</summary>
    public long MaxResponseBodyBytes { get; init; } = Limits.BodyBytes;
}

/// <summary>Borrow a readable stream for one exchange. With a length, send that
/// exact prefix. Without a length, send chunks through EOF. The caller owns Source.</summary>
public sealed record ClientUpload(Stream Source, long? Length = null)
{
    /// <summary>Send trailer fields after a chunked upload. Not allowed with a Length.</summary>
    public ClientTrailers? Trailers { get; init; }
}

/// <summary>Trailer fields for an upload, such as a digest of it. The client announces Names
/// before the content and calls Read once, after the source has ended. Read may leave out a
/// name and may repeat one, but any other field fails the upload. Each name is an X- field,
/// Content-Digest, Repr-Digest or Server-Timing. A server may ignore trailers.</summary>
public sealed record ClientTrailers(IReadOnlyList<string> Names, Func<CancellationToken, ValueTask<IReadOnlyList<HttpField>>> Read);

public sealed record ClientRequest(string Method, string Target, ReadOnlyMemory<byte> Body = default)
{
    /// <summary>Supply either Upload or a nonempty Body. Keep the source exclusive until completion.</summary>
    public ClientUpload? Upload { get; init; }
    /// <summary>For cleartext HTTP through a forward proxy, set the origin host[:port] for this request.</summary>
    public string? ForwardAuthority { get; init; }
    public bool ExpectContinue { get; init; }
    /// <summary>Send Connection: close. The client closes the connection after the final response to
    /// this request and refuses another send, whatever the response says. In a pipeline, set it on
    /// the last request only.</summary>
    public bool Close { get; init; }
    /// <summary>Called with each complete interim reply, such as 103 Early Hints, in order. The
    /// client waits for it before it reads on. An exception fails the exchange. Its fields are
    /// advice from the server and never part of the final reply.</summary>
    public Func<ClientInterim, CancellationToken, ValueTask>? OnInterim { get; init; }
    public List<HttpField> Headers { get; } = [];
    // For ClientReply. Called once with the final head, before any content.
    internal Action<ClientHead>? OnHead { get; init; }
    // A proxy learns only from the end that content in chunks is empty.
    internal bool Forwarded { get; init; }
}

/// <summary>A reply with a 1xx status, other than 101. The final reply is still to come.</summary>
public sealed record ClientInterim(int StatusCode, IReadOnlyList<HttpField> Headers);

public sealed record ClientResponse(int StatusCode, IReadOnlyList<HttpField> Headers,
    ReadOnlyMemory<byte> Body, IReadOnlyList<HttpField> Trailers)
{
    /// <summary>Null for buffered sends. For downloads Body is empty and this counts decoded bytes.</summary>
    public long? StreamedBytes { get; internal init; }
}

/// <summary>Owns an already connected duplex stream. Send one request or bounded pipeline at a time.
/// Before each use after the first, a NetworkStream, or TLS from <see cref="ClientTls"/> over one, is checked for unrequested bytes or an end of
/// stream. Any other stream is not, so its owner must not offer it for reuse if it may hold either.</summary>
public sealed partial class ClientConnection : IAsyncDisposable
{
    const int Ready = 0, Busy = 1, Closed = 2;
    readonly Stream transport;
    readonly string authority;
    readonly ClientOptions options;
    int state;
    bool used;

    public ClientConnection(Stream transport, string authority, ClientOptions? options = null)
    {
        ArgumentNullException.ThrowIfNull(transport);
        ArgumentNullException.ThrowIfNull(authority);
        if (!transport.CanRead || !transport.CanWrite) throw new ArgumentException("Expected a duplex stream", nameof(transport));
        if (!Wire.ClientAuthority(authority)) throw new ArgumentException("Invalid authority", nameof(authority));
        this.options = options ?? new();
        if (this.options.ExchangeTimeout.TotalMilliseconds is < 1 or > int.MaxValue ||
            this.options.ContinueTimeout.TotalMilliseconds is < 1 or > int.MaxValue || this.options.MaxInterim < 0 ||
            this.options.MaxPipelineRequests < 0 ||
            this.options.MaxRequestBodyBytes is < 0 or > Limits.StreamBytes ||
            this.options.MaxResponseBodyBytes is < 0 or > Limits.StreamBytes)
            throw new ArgumentOutOfRangeException(nameof(options));
        this.transport = transport;
        this.authority = authority;
    }

    public bool CanSend => Volatile.Read(ref state) == Ready;

    public ValueTask<ClientResponse> SendAsync(ClientRequest request, CancellationToken cancellationToken = default) =>
        SendCoreAsync(request, null, cancellationToken);

    /// <summary>Write decoded content, including error bodies, to a caller-owned stream.
    /// A failure can leave a prefix. Publish the destination only after this completes.
    /// The destination is neither flushed nor disposed by the client.</summary>
    public ValueTask<ClientResponse> DownloadAsync(ClientRequest request, Stream destination,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(destination);
        if (ReferenceEquals(destination, transport) || !destination.CanWrite)
            throw new ArgumentException("Expected a separate writable destination", nameof(destination));
        return SendCoreAsync(request, destination, cancellationToken);
    }

    readonly LateBuffer late = new();
    // The deadline of the last exchange, stopped and ready for the next.
    CancellationTokenSource? clock;

    async ValueTask<ClientResponse> SendCoreAsync(ClientRequest request, Stream? destination,
        CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(request);
        if (Interlocked.CompareExchange(ref state, Busy, Ready) != Ready)
            throw new InvalidOperationException("Connection is busy or closed");
        Offered = false;
        bool reusable = true;
        CancellationTokenSource? timeout = null;
        try
        {
            timeout = Interlocked.Exchange(ref clock, null) ?? new();
            using var caller = cancellationToken.UnsafeRegister(static source => ((CancellationTokenSource)source!).Cancel(), timeout);
            timeout.CancelAfter(Limit ?? options.ExchangeTimeout);
            using var wire = new Wire(transport, timeout.Token, late) { DownloadDestination = destination };
            wire.PrepareRequest(authority, request, options.MaxRequestBodyBytes);
            timeout.Token.ThrowIfCancellationRequested();
            // From the first attempted write through complete framing, every
            // failure is terminal. Never replay a request on an uncertain stream.
            reusable = false;
            CheckUnread();
            Offered = true;
            ClientResponse response;
            bool keep;
            try
            {
                (response, keep) = await wire.ExchangeAsync(request, options, timeout);
                timeout.Token.ThrowIfCancellationRequested();
            }
            catch (Exception error)
            {
                Heard = wire.Heard;
                Failure = Blame(error, wire.CallerFailed, timeout.IsCancellationRequested, cancellationToken.IsCancellationRequested);
                throw;
            }
            // RFC 9112 §9.6. We said this is the last request, so it is.
            reusable = keep && !request.Close;
            return response;
        }
        catch (Wire.Rejection ex)
        {
            throw new InvalidDataException("Response exceeds the configured limits", ex);
        }
        finally
        {
            // Application code may have left a callback on its token. Then use a new source.
            if (reusable && transport is (NetworkStream or TlsStream) && destination == null && request.Upload == null && timeout!.TryReset())
                clock = timeout;
            else timeout?.Dispose();
            if (reusable) Interlocked.CompareExchange(ref state, Ready, Busy);
            else await RetireAsync();
        }
    }

    /// <summary>Failure of automatic transport disposal, observable after the
    /// exchange completes. Explicit disposal reports errors to its caller.</summary>
    public Exception? RetirementError { get; private set; }

    // A completed final stays complete (RFC 9112 §9.2). A failed request
    // must also keep its original error, including caller cancellation.
    // DisposeAsync revokes send permission before entering transport code.
    async ValueTask RetireAsync()
    {
        try { await DisposeAsync(); }
        catch (Exception error) { RetirementError = error; }
    }

    // For ClientPool. Whether the last request may have been sent, and what ended it.
    internal bool Offered { get; private set; }
    internal ClientFailureReason? Failure { get; private set; }
    internal bool Heard { get; private set; }
    // What is left of the time for a request that is sent again.
    internal TimeSpan? Limit { get; set; }

    static ClientFailureReason Blame(Exception error, bool caller, bool expired, bool canceled) => error switch
    {
        _ when canceled => ClientFailureReason.Canceled,
        _ when caller => ClientFailureReason.Local,
        OperationCanceledException when expired => ClientFailureReason.TimedOut,
        InvalidDataException or Wire.Rejection => ClientFailureReason.BadReply,
        _ => ClientFailureReason.Ended
    };

    // Whether this transport can show what a peer did while idle.
    internal bool Checkable => transport is NetworkStream or TlsStream { Checkable: true };

    // True only after CheckUnread refused a request. ClientPool may then send it elsewhere.
    internal bool Unsent { get; private set; }

    // RFC 9112 §9.2. No request is outstanding here, so nothing the peer has
    // already sent can answer the next one. The wire's own buffer was empty
    // when the last exchange ended, but the socket may hold more, or the end
    // of the stream (#185). Bytes still on their way cannot be seen. Another
    // kind of stream has no such question to ask, so only its buffer counted.
    // The caller owns the state. Nothing of this request has been sent.
    void CheckUnread()
    {
        bool first = !used;
        used = true;
        if (first || !Checkable) return;
        Unsent = true;
        bool waiting;
        try { waiting = transport is NetworkStream network ? network.Socket.Poll(0, SelectMode.SelectRead) : !((TlsStream)transport).Quiet(); }
        catch (SocketException error) { throw new IOException("The connection failed before the request was sent", error); }
        if (waiting) throw new IOException("The peer sent unrequested bytes or closed the connection. The request was not sent");
        Unsent = false;
    }

    public ValueTask DisposeAsync() =>
        Interlocked.Exchange(ref state, Closed) == Closed ? default : transport.DisposeAsync();
}
