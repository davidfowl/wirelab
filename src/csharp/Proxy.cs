using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

public sealed record ProxyOptions
{
    /// <summary>What stands for this proxy in Via. A request that already carries it has come around
    /// and is refused, so give each deployment its own. It says nothing about a host.</summary>
    public required string Name { get; init; }
    /// <summary>More fields that only this proxy may write, such as a user name that it has verified.
    /// They are always removed from a client's request, also when nothing replaces them.</summary>
    public IReadOnlyList<string> Own { get; init; } = [];
    /// <summary>The most further proxies that an OPTIONS request with Max-Forwards may pass.</summary>
    public int MaxForwards { get; init; } = 10;
    /// <summary>Forward a target with a segment that is one or two dots. An origin may resolve it
    /// to another path than the one a handler checked.</summary>
    public bool AllowDotSegments { get; init; }
    /// <summary>Called with each failure. The client only learns a status.</summary>
    public Action<Exception>? Failed { get; init; }
}

/// <summary>Forwards the requests of a server to the one origin of a pool, which it does not own.
/// spec/PROXY.md has the rules and the reasons.</summary>
public sealed class Proxy
{
    // RFC 9110 §7.6.1, whether Connection names them or not.
    static readonly string[] Hop =
    [
        "connection", "proxy-connection", "keep-alive", "te", "trailer", "transfer-encoding",
        "upgrade", "http2-settings", "proxy-authenticate", "proxy-authorization"
    ];
    static readonly string[] Written = ["host", "content-length", "expect", "date", "forwarded", "x-real-ip"];
    const string Allow = "GET, HEAD, POST, PUT, PATCH, DELETE, OPTIONS";

    readonly ClientPool pool;
    readonly ProxyOptions options;
    readonly HashSet<string> removed, own;

    public Proxy(ClientPool pool, ProxyOptions options)
    {
        ArgumentNullException.ThrowIfNull(pool);
        ArgumentNullException.ThrowIfNull(options);
        if (!IsToken(options.Name)) throw new ArgumentException("Expected a token as the name", nameof(options));
        ArgumentOutOfRangeException.ThrowIfNegative(options.MaxForwards, nameof(options));
        foreach (var name in options.Own)
            if (!IsToken(name) || Hop.Contains(Fold(name)) || Fold(name) is "host" or "content-length" or "expect" or "date" or "via" or "max-forwards")
                throw new ArgumentException($"The proxy cannot give away the field {name}", nameof(options));
        this.pool = pool;
        this.options = options;
        own = [.. options.Own.Select(Fold)];
        removed = [.. Hop, .. Written, .. own];
    }

    /// <summary>Send a request to the origin and return its reply, from a streaming handler. Return the
    /// result at once, since its content still comes from the origin. A failure becomes a status.</summary>
    /// <param name="fields">Fields to add, such as X-Forwarded-For or one of <see cref="ProxyOptions.Own"/>.
    /// The caller vouches for them.</param>
    public async ValueTask<HttpResponse> ForwardAsync(HttpRequest request, HttpRequestBody body,
        IReadOnlyList<HttpField>? fields = null, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        ArgumentNullException.ThrowIfNull(body);
        if (Prepare(request, body, fields ?? [], out var outgoing, out var source) is { } refusal) return refusal;
        ClientReply reply;
        var asker = new Asker(body.Peer, source, cancellationToken);
        try
        {
            reply = await pool.OpenAsync(outgoing!, asker.Token);
        }
        catch (ClientCanceledException) when (asker.Left && !cancellationToken.IsCancellationRequested)
        {
            // Nobody is left to tell, and the origin did nothing wrong.
            asker.Dispose();
            body.Cut();
            return new(502);
        }
        catch (ClientCanceledException) { asker.Dispose(); throw; }
        catch (Exception error) when (error is IClientFailure)
        {
            asker.Dispose();
            options.Failed?.Invoke(error);
            return new(((IClientFailure)error).Reason switch
            {
                ClientFailureReason.Refused => 400,
                ClientFailureReason.PoolFull or ClientFailureReason.PoolClosed => 503,
                ClientFailureReason.TimedOut => 504,
                _ => 502
            });
        }
        catch (Exception) { asker.Dispose(); throw; }
        _ = reply.Completion.ContinueWith(static (_, state) => ((Asker)state!).Dispose(), asker, TaskScheduler.Default);
        // The server takes the request body back when the handler returns. If the upload is
        // over, as after a refusal, only its last read is left. A reply with content can go
        // out beside the upload. One without says all when the request has ended.
        bool both = false;
        if (source is { Ended: false })
        {
            if (!reply.Uploading) await source.StoppedAsync();
            else if (reply.HasContent) both = await source.PauseAsync();
            else if (!await source.EndedAsync(reply))
            {
                await reply.DisposeAsync();
                return new(502);
            }
        }
        var response = Answer(reply, request.Method == "HEAD", both ? source : null);
        if (response == null || !reply.HasContent) await reply.DisposeAsync();
        if (response != null) return response;
        options.Failed?.Invoke(new InvalidDataException("The reply cannot be passed on"));
        return new(502);
    }

    HttpResponse? Prepare(HttpRequest request, HttpRequestBody body, IReadOnlyList<HttpField> fields,
        out ClientRequest? outgoing, out Source? source)
    {
        outgoing = null;
        source = null;
        if (request.Method is "CONNECT" or "TRACE") return new(405) { Headers = { new("Allow", Allow) } };
        var target = Target(request);
        if (!options.AllowDotSegments && HasDotSegment(target)) return new(400);
        if (Named(request.Headers) is not { } named) return new(400);

        var kept = new List<HttpField>();
        string? via = null;
        int? hops = null;
        bool expect = false;
        foreach (var field in request.Headers)
        {
            var name = Fold(field.Name);
            // A loop has to be seen even if the last sender named Via in Connection.
            if (name == "via")
            {
                if (Mentions(field.Value, options.Name)) return new(508);
                if (!named.Contains(name)) via = via == null ? field.Value : $"{via}, {field.Value}";
                continue;
            }
            if (name == "expect") expect = true;
            if (removed.Contains(name) || name.StartsWith("x-forwarded-", StringComparison.Ordinal) || named.Contains(name)) continue;
            if (name == "max-forwards" && request.Method == "OPTIONS")
            {
                if (hops != null || Hops(field.Value) is not { } left) return new(400);
                hops = left;
                continue;
            }
            kept.Add(field);
        }
        // RFC 9110 §7.6.2. At zero we are the last recipient. lean/Proxy.lean has the rule.
        if (hops == 0) return new(200) { Headers = { new("Allow", Allow) } };
        if (hops is { } more) kept.Add(new("Max-Forwards", Math.Min(more - 1, options.MaxForwards).ToString()));

        // Ours go in last, after the removals, so that no client can take one out.
        kept.Add(new("Via", via == null ? $"1.1 {options.Name}" : $"{via}, 1.1 {options.Name}"));
        foreach (var field in fields)
        {
            var name = Fold(field.Name);
            if (!own.Contains(name) && !name.StartsWith("x-forwarded-", StringComparison.Ordinal) && name is not ("forwarded" or "x-real-ip"))
                throw new ArgumentException($"Name {field.Name} in ProxyOptions.Own, so that no client can send it", nameof(fields));
            kept.Add(field);
        }

        // Framing comes from the body that the server reads, never from a field.
        if (body.ContentLength != 0) source = new(body);
        bool asked = expect && source != null;
        var writing = new SemaphoreSlim(1); // For a 100 and an interim reply at the same time.
        if (source != null) source.Writing = writing;
        outgoing = new(request.Method, target)
        {
            Upload = source == null ? null : new(source, body.ContentLength),
            ExpectContinue = asked,
            Forwarded = true,
            // RFC 9110 §15.2. If we asked for a 100, the upload passes it on.
            OnInterim = (interim, stop) => asked && interim.StatusCode == 100 ? default : PassAsync(interim, body, writing, stop)
        };
        outgoing.Headers.AddRange(kept);
        return null;
    }

    static async ValueTask PassAsync(ClientInterim interim, HttpRequestBody body, SemaphoreSlim writing, CancellationToken cancellation)
    {
        if (Passed(interim.Headers) is not { } fields) throw new InvalidDataException("The interim reply cannot be passed on");
        var head = new StringBuilder("HTTP/1.1 ").Append(interim.StatusCode).Append(interim.StatusCode == 103 ? " Early Hints\r\n" : " \r\n");
        foreach (var (name, value) in fields) head.Append(name).Append(": ").Append(value).Append("\r\n");
        var bytes = Encoding.ASCII.GetBytes(head.Append("\r\n").ToString());
        await writing.WaitAsync(cancellation);
        try { await body.InterimAsync(bytes, cancellation); }
        finally { writing.Release(); }
    }

    HttpResponse? Answer(ClientReply reply, bool head, Source? upload)
    {
        if (reply.StatusCode == 426 || Passed(reply.Headers) is not { } fields) return null;
        // A reply to HEAD has no content but may state how long it would be.
        // Our server states at most 2 GiB. It sends more in chunks.
        int? length = head ? Stated(reply.Headers) : reply.ContentLength is <= int.MaxValue and var known ? (int)known : null;
        var response = upload != null
            ? HttpResponse.Duplex(async (input, body, _) =>
            {
                upload.Resume(input);
                // This ends when both directions have.
                await using (reply) await reply.CopyToAsync(new Sink(body));
                await input.DrainAsync();
            }, reply.StatusCode)
            : reply.HasContent || head && reply.StatusCode is not (204 or 205 or 304)
            ? HttpResponse.Stream(async (body, _) =>
            {
                await using (reply) await reply.CopyToAsync(new Sink(body));
            }, length, reply.StatusCode)
            : new(reply.StatusCode);
        foreach (var field in fields) response.Headers.Add(field);
        return response;
    }

    // What of a reply goes to the client, or null if it cannot be written.
    static List<HttpField>? Passed(IReadOnlyList<HttpField> fields)
    {
        if (Named(fields) is not { } named) return null;
        var kept = new List<HttpField>();
        int size = 0;
        foreach (var field in fields)
        {
            var name = Fold(field.Name);
            if (Hop.Contains(name) || name is "content-length" or "date" || named.Contains(name)) continue;
            // The server refuses these after we have returned. Refuse them here, as a bad reply.
            if (!IsToken(field.Name) || field.Value.Any(static c => c is not ('\t' or (>= ' ' and <= '~')))) return null;
            size += field.Name.Length + field.Value.Length + 4;
            kept.Add(field);
        }
        // Room for the fields that the server adds: Date, Connection and the framing.
        return kept.Count > Limits.Fields - 4 || size > Limits.SectionBytes - 1024 ? null : kept;
    }

    // Some applications read X_Real_IP and X-Real-IP as one name.
    static string Fold(string name) => name.Replace('_', '-').ToLowerInvariant();

    // Null for a Connection field that is not a list of tokens.
    static HashSet<string>? Named(IReadOnlyList<HttpField> fields)
    {
        var names = new HashSet<string>();
        foreach (var (name, value) in fields)
        {
            if (!name.Equals("connection", StringComparison.OrdinalIgnoreCase)) continue;
            foreach (var part in value.Split(','))
            {
                var option = part.Trim(' ', '\t');
                if (option.Length == 0) continue;
                if (!IsToken(option)) return null;
                names.Add(Fold(option));
            }
        }
        return names;
    }

    // RFC 9112 §3.2.2. The authority of an absolute target is not ours to follow.
    static string Target(HttpRequest request)
    {
        var target = request.Target;
        if (target[0] is '/' or '*') return target;
        int start = target.IndexOf("://", StringComparison.Ordinal) + 3;
        int path = target.AsSpan(start).IndexOfAny('/', '?');
        if (path < 0) return request.Method == "OPTIONS" ? "*" : "/"; // §3.2.4
        path += start;
        return target[path] == '?' ? "/" + target[path..] : target[path..];
    }

    static bool HasDotSegment(string target)
    {
        int end = target.IndexOf('?');
        var path = end < 0 ? target : target[..end];
        foreach (var segment in path.Split('/'))
            if (segment.Length is > 0 and <= 6 &&
                segment.Replace("%2e", ".", StringComparison.OrdinalIgnoreCase) is "." or "..") return true;
        return false;
    }

    static bool Mentions(string value, string name) =>
        value.Split([' ', '\t', ',', '(', ')']).Contains(name, StringComparer.OrdinalIgnoreCase);

    static int? Hops(string value)
    {
        if (value.Length == 0 || value.Any(static c => !char.IsAsciiDigit(c))) return null;
        return int.TryParse(value, out int hops) ? hops : int.MaxValue;
    }

    static int? Stated(IReadOnlyList<HttpField> fields)
    {
        foreach (var (name, value) in fields)
            if (name.Equals("content-length", StringComparison.OrdinalIgnoreCase)) return int.TryParse(value, out int length) ? length : null;
        return null;
    }

    static bool IsToken(string text) =>
        !string.IsNullOrEmpty(text) && text.All(static c => char.IsAsciiLetterOrDigit(c) || "!#$%&'*+-.^_`|~".Contains(c));

    // The request's content as the client's upload. It reads into its own buffer: the client may stop
    // waiting for a slow sender, and the read that is left behind must not touch the client's memory.
    sealed class Source(HttpRequestBody body) : ReadOnly
    {
        // Whoever holds this may use the body.
        readonly SemaphoreSlim use = new(1);
        readonly CancellationTokenSource pause = new();
        volatile TaskCompletionSource? paused;
        CancellationTokenSource? either;
        CancellationToken token;
        readonly byte[] buffer = new byte[Limits.ReadBufferBytes];
        readonly TaskCompletionSource ended = new(TaskCreationOptions.RunContinuationsAsynchronously);
        int? left = body.ContentLength;
        volatile Task<int>? last;
        volatile bool stopped;
        internal SemaphoreSlim Writing = null!;
        // Nothing reads the request any more.
        internal bool Quiet => quiet || ended.Task.IsCompleted;
        volatile bool quiet;
        internal bool Ended => ended.Task.IsCompleted;

        // The server is about to take the body back while the upload goes on. False if the
        // upload has just ended. Only a wait can be interrupted, not a read in a chunk's size.
        internal async ValueTask<bool> PauseAsync()
        {
            paused = new(TaskCreationOptions.RunContinuationsAsynchronously);
            pause.Cancel();
            await use.WaitAsync();
            return !Ended;
        }

        // Go on with the same content, as the server gives it back.
        internal void Resume(HttpRequestBody same)
        {
            body = same;
            var waiting = paused!;
            paused = null;
            use.Release();
            waiting.SetResult();
        }

        public override async ValueTask<int> ReadAsync(Memory<byte> destination, CancellationToken cancellation = default)
        {
            if (stopped) throw new OperationCanceledException();
            var read = FillAsync(Math.Min(buffer.Length, destination.Length), cancellation);
            int count = read.IsCompletedSuccessfully ? read.Result : await Watch(read.AsTask(), cancellation);
            buffer.AsMemory(0, count).CopyTo(destination);
            left -= count;
            if (count == 0 || left == 0) ended.TrySetResult();
            return count;
        }

        async ValueTask<int> FillAsync(int size, CancellationToken cancellation)
        {
            while (true)
            {
                if (paused is { } waiting) await waiting.Task.WaitAsync(cancellation);
                await use.WaitAsync(cancellation);
                try
                {
                    if (paused != null) continue;
                    if (body.Grant)
                    {
                        await Writing.WaitAsync(cancellation);
                        try { await body.GrantAsync(); }
                        finally { Writing.Release(); }
                    }
                    if (await WaitAsync(cancellation)) return await body.ReadAsync(buffer.AsMemory(0, size));
                }
                finally { use.Release(); }
            }
        }

        // False if the body has to be given up first.
        async ValueTask<bool> WaitAsync(CancellationToken cancellation)
        {
            if (pause.IsCancellationRequested)
            {
                // It is paused once at most.
                await body.WaitAsync(cancellation);
                return true;
            }
            // The client gives every read the same token.
            if (either == null || token != cancellation) (either, token) = (CancellationTokenSource.CreateLinkedTokenSource(cancellation, pause.Token), cancellation);
            try { await body.WaitAsync(either.Token); }
            catch (OperationCanceledException) when (!cancellation.IsCancellationRequested) { return false; }
            return true;
        }

        async Task<int> Watch(Task<int> read, CancellationToken cancellation)
        {
            last = read;
            _ = read.ContinueWith(static task => _ = task.Exception, TaskContinuationOptions.OnlyOnFaulted);
            return await read.WaitAsync(cancellation);
        }

        // Only a read that the server can no longer interrupt takes time here,
        // such as one inside a chunk's size, and the body timeout ends it.
        internal async ValueTask StoppedAsync()
        {
            stopped = true;
            if (last is { } read)
            {
                try { await read; }
                catch (Exception) { }
            }
            quiet = true;
        }

        // False if the exchange failed first, so the end will never come.
        internal async ValueTask<bool> EndedAsync(ClientReply reply)
        {
            await Task.WhenAny(ended.Task, reply.Completion);
            return ended.Task.IsCompleted;
        }
    }

    // Ends the exchange with the origin when the client has given up. It counts as gone
    // if it closed, reset or only stopped sending, as for nginx and Go. A request that it
    // sent before that can hide it, and then the time limits apply.
    sealed class Asker : IDisposable
    {
        static readonly TimeSpan Look = TimeSpan.FromSeconds(1);
        readonly CancellationTokenSource stop;
        readonly Timer? timer;
        readonly Socket? socket;
        readonly WatchedStream? watched;
        readonly Source? source;
        volatile bool left;

        internal Asker(Stream? peer, Source? source, CancellationToken cancellation)
        {
            stop = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
            Token = stop.Token;
            watched = peer as WatchedStream;
            socket = watched?.Socket ?? (peer as NetworkStream)?.Socket;
            this.source = source;
            if (socket != null) timer = new(static state => ((Asker)state!).Check(), this, Look, Look);
        }

        internal CancellationToken Token { get; }
        internal bool Left => left;

        void Check()
        {
            // While the upload reads the same socket it finds the end by itself. Afterwards the
            // server may drop a reply because the upload was bad, and nobody else would tell us.
            if (source is { Quiet: false }) return;
            try
            {
                bool gone = watched is { PeerEnded: true } || socket!.Poll(0, SelectMode.SelectError)
                    || socket.Poll(0, SelectMode.SelectRead) && socket.Available == 0;
                if (!gone) return;
                left = true;
                Give();
            }
            catch (ObjectDisposedException) { Give(); }
            catch (SocketException) { }
        }

        void Give()
        {
            try { stop.Cancel(); }
            catch (ObjectDisposedException) { } // The exchange has just ended.
        }

        public void Dispose()
        {
            timer?.Dispose();
            stop.Dispose();
        }
    }

    sealed class Sink(HttpResponseBody body) : WriteOnly
    {
        public override ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken cancellation = default) =>
            body.WriteAsync(bytes, cancellation);
    }

    abstract class ReadOnly : Stream
    {
        public override bool CanRead => true;
        public override bool CanSeek => false;
        public override bool CanWrite => false;
        public override long Length => throw new NotSupportedException();
        public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
        public override void Flush() => throw new NotSupportedException();
        public override int Read(byte[] buffer, int offset, int count) => throw new NotSupportedException();
        public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
        public override void SetLength(long value) => throw new NotSupportedException();
        public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();
    }

    abstract class WriteOnly : ReadOnly
    {
        public override bool CanRead => false;
        public override bool CanWrite => true;
    }
}
