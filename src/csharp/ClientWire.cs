using System;
using System.IO;
using System.Net.Sockets;
using System.Runtime.CompilerServices;
using System.Threading;
using System.Threading.Tasks;
using Http11;

sealed partial class Wire
{
    internal Stream? DownloadDestination { get; init; }
    // The caller's source, destination or callback failed, and not because time ran out.
    internal bool CallerFailed { get; private set; }
    long? clientBodyLimit;

    // Always false, so the exception goes on as it was.
    bool NoteCaller()
    {
        if (!token.IsCancellationRequested) CallerFailed = true;
        return false;
    }

    // Tells a failed destination from a failed transport.
    sealed class Destination(Stream inner, Wire wire) : Stream
    {
        public override async ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken cancellation = default)
        {
            try { await inner.WriteAsync(bytes, cancellation); }
            catch (Exception) when (wire.NoteCaller()) { throw; }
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

    long downloaded;
    Action<ClientHead>? headObserver;
    bool uploading;

    internal static bool ClientAuthority(string authority) =>
        authority.Length <= Limits.LineBytes - "Host: ".Length && Host(authority);

    internal void PrepareRequest(string authority, ClientRequest request, long requestLimit)
    {
        var method = request.Method;
        var path = request.Target;
        var destination = request.ForwardAuthority;
        if (string.IsNullOrEmpty(method) || method is "CONNECT" || string.IsNullOrEmpty(path) ||
            destination != null && !ClientAuthority(destination))
            throw new InvalidDataException("Invalid method, target or origin authority");

        // RFC 9112 §§3.2.2, 3.2.4. Server-wide OPTIONS uses an empty path
        // through a proxy. A slash would select the root resource instead.
        bool star = path == "*";
        long targetLength = destination == null ? path.Length :
            "http://"u8.Length + (long)destination.Length + (star ? 0 : path.Length);
        if (method.Length + targetLength + "  HTTP/1.1"u8.Length > Limits.LineBytes ||
            !(star ? method == "OPTIONS" : path.StartsWith('/') && Component(path, true)))
            throw new InvalidDataException("Invalid or unsupported request line");
        foreach (char c in method) if (!Token(c)) throw new InvalidDataException("Invalid method");
        if (request.Upload is { } upload &&
            (!request.Body.IsEmpty || upload.Source is not { CanRead: true } ||
             ReferenceEquals(upload.Source, transport) || ReferenceEquals(upload.Source, DownloadDestination)))
            throw new ArgumentException("Expected a separate readable upload source and an empty Body", nameof(request));
        bool chunked = request.Upload is { Length: null };
        long length = request.Upload?.Length ?? request.Body.Length;
        if (length < 0 || length > requestLimit || request.Body.Length > Limits.BodyBytes ||
            (chunked || length > 0) && method is "GET" or "HEAD" or "TRACE" or "DELETE" or "OPTIONS")
            throw new InvalidDataException("Unsupported request body");
        if (request.ExpectContinue && !chunked && length == 0)
            throw new InvalidDataException("100-continue requires request content");
        bool sized = request.Upload != null || length != 0 || method is "POST" or "PUT" or "PATCH";
        announced = AnnounceTrailers(request.Upload);
        if (request.Headers.Count > Limits.Fields - (sized ? 2 : 1) - (announced != null ? 1 : 0) - (request.ExpectContinue ? 1 : 0) - (request.Close ? 1 : 0))
            throw new InvalidDataException("Too many fields");

        // RFC 9112 §§3.2 and 6.3. Own Host and framing. Validate the entire
        // section before sending even the first byte of the request line.
        output.AsciiText(method);
        output.Append(" "u8);
        if (destination != null)
        {
            output.Append("http://"u8);
            output.AsciiText(destination);
        }
        if (!star || destination == null) output.AsciiText(path);
        output.Append(" HTTP/1.1\r\n"u8);
        output.Field("Host", SelectAuthority(destination, authority), 0);
        foreach (var (name, value) in request.Headers)
        {
            if (ReservedHeaders.Contains(name) && !string.Equals(name, "date", StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("Reserved request field");
            output.Field(name, value, 0);
        }
        if (request.Close) output.Append("Connection: close\r\n"u8);
        if (request.ExpectContinue) output.Append("Expect: 100-continue\r\n"u8);
        if (chunked)
        {
            output.Append("Transfer-Encoding: chunked\r\n"u8);
            // RFC 9110 §6.6.2. Tell the recipient which fields to expect.
            if (announced != null) output.Field("Trailer", string.Join(", ", announced), 0);
        }
        else if (sized)
        {
            output.Append("Content-Length: "u8);
            output.Number(length);
            output.Append("\r\n"u8);
        }
        output.Append("\r\n"u8);
        if (output.Count > Limits.SectionBytes) throw new InvalidDataException("Request head too large");
    }

    static bool StopUpload(int status, bool writing) => writing && status >= 400;

    // RFC 9112 §§9.2–9.3. Only one request is outstanding. Once its
    // response ends, no buffered byte can belong to a later request.
    static bool ClientReuse(bool closing, int buffered) => !closing && buffered == 0;

    enum ContinueAction { Wait, Send, Deliver, Reject }

    static ContinueAction OnContinueHead(int status, int remaining)
    {
        if (status is < 100 or 101 or > 599) return ContinueAction.Reject;
        if (status >= 200) return ContinueAction.Deliver;
        if (remaining == 0) return ContinueAction.Reject;
        return status == 100 ? ContinueAction.Send : ContinueAction.Wait;
    }

    // RFC 9110 §10.1.1 permits sending after a bounded wait. A timer
    // applies only between heads. Never cancel a partially parsed head and
    // then try to parse its suffix as the start of another response.
    async Task<bool> AwaitResponseStartAsync(CancellationToken silence)
    {
        if (pos < end) return true;
        if (silence.IsCancellationRequested) return false;
        try
        {
            pos = end = 0;
            end = await transport.ReadAsync(ReadWindow, silence);
            if (end == 0) throw new EndOfStreamException();
            return true;
        }
        catch (OperationCanceledException) when (silence.IsCancellationRequested && !token.IsCancellationRequested)
        {
            return false;
        }
    }

    // Our client's socket reads rent their buffer when the reply arrives.
    readonly LateBuffer? late;

    internal Wire(Stream transport, CancellationToken token, LateBuffer late) : this(transport, token) =>
        this.late = transport is NetworkStream ? late : null;

    // The read has ended, so nothing else uses the array. Dispose clears it.
    void TakeLate()
    {
        if (input.Length == 0) input = late!.Take();
    }

    // Some byte came back, so the peer has read at least a part of the request.
    internal bool Heard { get; private set; }

    // Each of these internal operations has one awaiter.
    internal async ValueTask<(ClientResponse Response, bool Reusable)> ExchangeAsync(
        ClientRequest request, ClientOptions options, CancellationTokenSource exchange)
    {
        int remaining = options.MaxInterim;
        // A reply kept in memory never gets the larger limit of a stream.
        clientBodyLimit = DownloadDestination == null
            ? Math.Min(options.MaxResponseBodyBytes, Limits.BodyBytes) : options.MaxResponseBodyBytes;
        // A short body leaves with its head in one write. It then runs beside
        // the reader like any other body, so an early refusal is still seen.
        bool joined = request.Upload == null && !request.ExpectContinue &&
            !request.Body.IsEmpty && request.Body.Length <= output.Free;
        if (joined) output.Append(request.Body.Span);
        else
        {
            await transport.WriteAsync(output.Written, token);
            token.ThrowIfCancellationRequested();
            output.Dispose();
        }
        responseFields = [];
        observer = request.OnInterim;
        headObserver = request.OnHead;
        if (request.ExpectContinue)
        {
            await transport.FlushAsync(token);
            token.ThrowIfCancellationRequested();
            using var wait = CancellationTokenSource.CreateLinkedTokenSource(token);
            wait.CancelAfter(options.ContinueTimeout);
            while (await AwaitResponseStartAsync(wait.Token))
            {
                Heard = true;
                var (status, mode, size, _) = await Head(false);
                var action = OnContinueHead(status, remaining);
                if (action == ContinueAction.Reject) throw new InvalidDataException("Invalid interim response");
                if (action == ContinueAction.Deliver)
                {
                    // An early final leaves the declared request incomplete.
                    ShutdownSend();
                    return (await CompleteClientReplyAsync(status, mode, size), false);
                }
                remaining--;
                if (observer != null) await ReportInterimAsync(status);
                if (action == ContinueAction.Send) break;
            }
            token.ThrowIfCancellationRequested();
        }
        if (request.Body.IsEmpty && (request.Upload == null || request.Upload.Length == 0))
        {
            await transport.FlushAsync(token);
            token.ThrowIfCancellationRequested();
            return await ReadClientReplyAsync(request.Method, remaining, null);
        }

        using var upload = CancellationTokenSource.CreateLinkedTokenSource(token);
        // Flush the request head before asking an application for bytes. A
        // producer can depend on the remote endpoint seeing that head.
        if (request.Upload != null && !request.ExpectContinue) await transport.FlushAsync(token);
        var writer = request.Upload is { } source
            ? WriteSourceAsync(source, options.MaxRequestBodyBytes, request.ExpectContinue && !request.Forwarded, exchange, upload.Token)
            : WriteClientBodyAsync(joined ? output.Written : request.Body, upload.Token);
        uploading = !writer.IsCompleted;
        if (writer.IsCompleted)
        {
            await writer;
            output.Dispose();
            return await ReadClientReplyAsync(request.Method, remaining, null);
        }

        // Keep read and write cancellation separate. A refusal can have a
        // body, and the caller still owns the upload buffer until we join.
        bool abandon = true;
        try
        {
            var reply = await ReadClientReplyAsync(request.Method, remaining, upload);
            abandon = StopUpload(reply.Response.StatusCode, true);
            return reply;
        }
        finally
        {
            if (abandon && !writer.IsCompleted) upload.Cancel();
            try { await writer; }
            catch (Exception e) when (abandon && !token.IsCancellationRequested && e is IOException or OperationCanceledException or ObjectDisposedException)
            {
                // A refusal or read failure takes precedence over an abandoned
                // send. No successful upload can escape a failed write.
            }
        }
    }

    async Task WriteClientBodyAsync(ReadOnlyMemory<byte> body, CancellationToken cancellation)
    {
        await transport.WriteAsync(body, cancellation);
        await transport.FlushAsync(cancellation);
    }

    async ValueTask<(ClientResponse Response, bool Reusable)> ReadClientReplyAsync(
        string method, int remaining, CancellationTokenSource? upload)
    {
        // Wait here and not inside the parser. Every nested call that waits
        // keeps an object, and most of a slow request is this wait (#331).
        if (pos == end) await Fill();
        Heard = true;
        var (status, mode, size, close) = await ReadFinalHeadAsync(method, remaining);
        // RFC 9112 §9.5. Stop at the error head. The peer may wait for
        // FIN before sending content. A general Stream has no half-close.
        if (StopUpload(status, upload != null))
        {
            close = true;
            uploading = false;
            upload!.Cancel();
            ShutdownSend();
        }
        var result = await CompleteClientReplyAsync(status, mode, size);
        return (result, ClientReuse(close, end - pos));
    }

    // RFC 9110 §15.2. The caller can keep the list, so the next head gets a new one.
    async ValueTask ReportInterimAsync(int status)
    {
        var fields = responseFields!;
        responseFields = [];
        try { await observer!(new(status, fields), token); }
        catch (Exception) when (NoteCaller()) { throw; }
        token.ThrowIfCancellationRequested();
    }

    async ValueTask<(int status, Mode mode, long size, bool close)> ReadFinalHeadAsync(string method, int remaining)
    {
        while (true)
        {
            // RFC 9112 §9.2. Keep the method outstanding across every 1xx.
            var (status, mode, size, close) = await Head(method == "HEAD");
            if (status < 200)
            {
                if (remaining-- == 0) throw new InvalidDataException("Too many interim responses");
                if (observer != null) await ReportInterimAsync(status);
                continue;
            }
            return (status, mode, size, close);
        }
    }

    void ShutdownSend()
    {
        if (transport is NetworkStream network)
        {
            try { network.Socket.Shutdown(SocketShutdown.Send); }
            catch (SocketException) { } // The peer may have closed.
        }
    }

    // The ordinary reader takes the last bytes of a long reply. It has room for
    // more, so it can see a peer that sends past the end (RFC 9112 §9.2).
    const int LastWindowBytes = Limits.ReadBufferBytes / 2;

    // How much of a long fixed reply to read straight into its body. Zero
    // leaves the next read to the ordinary buffer.
    static int DirectWindow(int left, int room)
    {
        int window = Math.Min(left - LastWindowBytes, room);
        return window < LastWindowBytes ? 0 : window;
    }

    async Task<HttpField[]> PumpFixedAsync(int size, BodyBuffer stage)
    {
        BeginPayload(Mode.Fixed, size);
        stage.Begin(Math.Min(size, end - pos), size);
        while (payloadEnd == null)
        {
            if (pos == end)
            {
                var room = stage.Window(size);
                int window = DirectWindow((int)payloadLeft, room.Length);
                if (window != 0)
                {
                    token.ThrowIfCancellationRequested();
                    int count = await transport.ReadAsync(room[..window], token);
                    if (count == 0) throw new EndOfStreamException();
                    if ((uint)count > (uint)window) throw new InvalidDataException("Read exceeds its window");
                    stage.Received(count);
                    payloadLeft -= count;
                    continue;
                }
            }
            int n = await PayloadAvailable();
            stage.Append(input.AsSpan(pos, n), size);
            AdvancePayload(n);
        }
        return payloadEnd;
    }

    async Task<ClientResponse> CompleteClientReplyAsync(int status, Mode mode, long size)
    {
        // RFC 9110 §15.3.6. A streaming 205 cannot retract content after
        // the first write. Still parse the last chunk and trailers (§6.5).
        if (DownloadDestination != null && !MayPublish(status, 1)) clientBodyLimit = 0;
        // Refuse a length that is too large before anyone has the head.
        if (mode == Mode.Fixed && size > clientBodyLimit) throw new Rejection(413);
        headObserver?.Invoke(new(status, responseFields!, mode is Mode.Fixed or Mode.Empty ? size : null,
            mode != Mode.Empty && !(mode == Mode.Fixed && size == 0), uploading));
        using var stage = DownloadDestination == null ? new BodyBuffer() : null;
        var trailers = stage != null && mode == Mode.Fixed && size is > Limits.ReadBufferBytes and <= Limits.BodyBytes
            ? await PumpFixedAsync((int)size, stage) : await Pump(mode, size, stage,
                DownloadDestination == null ? null : new Destination(DownloadDestination, this));
        token.ThrowIfCancellationRequested();
        if (!MayPublish(status, stage?.Length ?? downloaded)) throw new InvalidDataException("Content on 205");
        return new ClientResponse(status, responseFields!, stage?.Retain() ?? default,
            Array.ConvertAll(trailers, t => new HttpField(t.Name, t.Value)))
        {
            StreamedBytes = stage == null ? downloaded : null
        };
    }
}
