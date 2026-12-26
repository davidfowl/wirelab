using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

/// <summary>Read decoded content from body. Request.Body and Request.Trailers are empty.</summary>
public delegate ValueTask<HttpResponse> ProjectedStreamingHandler(ProjectedRequest request,
    HttpRequestBody body, CancellationToken cancellationToken);

/// <summary>Exact, case-sensitive method and parsed path. Queries do not participate.
/// Declare every initial field the handler needs, including any used for policy.</summary>
public sealed class Endpoint
{
    internal readonly (string Method, string Path) Key;
    readonly HeaderProjection headers;
    readonly RequestHandler? buffered;
    readonly StreamingRequestHandler? streaming;
    readonly EndpointField? field;
    readonly BorrowedRequestHandler? borrowed;
    readonly int? bodyLimit;
    readonly int? concurrency;

    Endpoint(string method, string path, HeaderProjection headers, int? maxBodyBytes,
        int? maxConcurrentRequests, RequestHandler? buffered, StreamingRequestHandler? streaming,
        EndpointField? field = null, BorrowedRequestHandler? borrowed = null)
    {
        if (!Wire.ValidHeaderName(method) || method == "CONNECT")
            throw new ArgumentException("Expected a method token for a path endpoint.", nameof(method));
        if (!Wire.ValidProjectionPath(path) || method.Length + path.Length + "  HTTP/1.1".Length > Limits.LineBytes)
            throw new ArgumentException("Expected a path without a query within the request-line limit.", nameof(path));
        ArgumentNullException.ThrowIfNull(headers);
        if (headers.Paths != null)
            throw new ArgumentException("Declare a single field selection for each endpoint.", nameof(headers));
        if (maxBodyBytes is < 0 or > Limits.BodyBytes) throw new ArgumentOutOfRangeException(nameof(maxBodyBytes));
        if (maxConcurrentRequests is <= 0) throw new ArgumentOutOfRangeException(nameof(maxConcurrentRequests));
        Key = (method, path);
        this.headers = headers;
        this.buffered = buffered;
        this.streaming = streaming;
        this.field = field;
        this.borrowed = borrowed;
        bodyLimit = maxBodyBytes;
        concurrency = maxConcurrentRequests;
    }

    /// <summary>Dispatch after reading and validating the whole body. Chunked uploads
    /// reserve the smaller of maxBodyBytes and the listener limit before Continue.</summary>
    public static Endpoint Buffered(string method, string path, HeaderProjection headers, ProjectedRequestHandler handler,
        int? maxBodyBytes = null, int? maxConcurrentRequests = null)
    {
        ArgumentNullException.ThrowIfNull(handler);
        return new(method, path, headers, maxBodyBytes, maxConcurrentRequests,
            (request, token) => handler(new ProjectedRequest(request, headers), token), null);
    }

    /// <summary>Validate field multiplicity before admission and Continue.
    /// Invoke the synchronous handler with borrowed buffered content.</summary>
    public static Endpoint Borrowed(string method, string path, EndpointField field, BorrowedRequestHandler handler,
        int? maxBodyBytes = null, int? maxConcurrentRequests = null)
    {
        ArgumentNullException.ThrowIfNull(field);
        ArgumentNullException.ThrowIfNull(handler);
        return new(method, path, field.Projection, maxBodyBytes, maxConcurrentRequests, null, null, field, handler);
    }

    /// <summary>Prepare one private UTF-8 representation at registration. The ordinary
    /// writer still owns Date, Connection, length and HEAD suppression.</summary>
    public static Endpoint FixedText(string method, string path, string text,
        int? maxBodyBytes = null, int? maxConcurrentRequests = null)
    {
        var response = new HttpResponse(200, Encoding.UTF8.GetBytes(text))
        {
            Headers = { new("Content-Type", "text/plain; charset=utf-8") }
        };
        return Borrowed(method, path, EndpointField.None, _ => response, maxBodyBytes, maxConcurrentRequests);
    }

    /// <summary>Dispatch after head validation and admission. Read or drain to the
    /// verified end for reuse. The decoded limit applies even when draining.</summary>
    public static Endpoint Streaming(string method, string path, HeaderProjection headers, ProjectedStreamingHandler handler,
        int? maxBodyBytes = null, int? maxConcurrentRequests = null)
    {
        ArgumentNullException.ThrowIfNull(handler);
        return new(method, path, headers, maxBodyBytes, maxConcurrentRequests, null,
            (request, body, token) => handler(new ProjectedRequest(request, headers), body, token));
    }

    internal ServerApplication Bind(ServerOptions options, EndpointSlots? shared)
    {
        int limit = Math.Min(options.MaxBodyBytes, bodyLimit ?? options.MaxBodyBytes);
        var slots = concurrency is int count ? new EndpointSlots(count, shared) : shared;
        return streaming == null
            ? new BufferedApplication(buffered, options, borrowed)
                { Projection = headers, Field = field, BodyLimit = limit, Slots = slots }
            : new StreamingApplication(streaming, options) { Projection = headers, BodyLimit = limit, Slots = slots };
    }
}

/// <summary>Build once. Connections served by this plan share the same body budget,
/// overall concurrency limit and endpoint limits. A missing endpoint returns 404
/// after head validation and closes if the request has unread content.</summary>
public sealed class EndpointPlan
{
    readonly ServerOptions options;
    readonly Func<ServerApplication> application;

    public EndpointPlan(ServerOptions options, ReadOnlySpan<Endpoint> endpoints, int? maxConcurrentRequests = null)
    {
        ArgumentNullException.ThrowIfNull(options);
        options.Validate(bind: true);
        if (maxConcurrentRequests is <= 0) throw new ArgumentOutOfRangeException(nameof(maxConcurrentRequests));
        this.options = options.BodyBudget != null ? options :
            options with { BodyBudget = new(options.MaxBufferedBodyBytes) };
        var shared = maxConcurrentRequests is int count ? new EndpointSlots(count) : null;
        var routes = new Dictionary<(string, string), ServerApplication>(endpoints.Length);
        foreach (var endpoint in endpoints)
        {
            ArgumentNullException.ThrowIfNull(endpoint);
            if (!routes.TryAdd(endpoint.Key, endpoint.Bind(this.options, shared)))
                throw new ArgumentException("Duplicate method and path.", nameof(endpoints));
        }
        var fallback = new BufferedApplication(static (_, _) => new(new HttpResponse(404)), this.options)
        {
            Projection = HeaderProjection.None, Endpoints = routes, Slots = shared
        };
        application = () => fallback;
    }

    public Task ListenAsync(CancellationToken cancellationToken = default) =>
        Wire.Listen(options, application, cancellationToken);

    public Task<ShutdownResult> ListenGracefullyAsync(CancellationToken stopping) =>
        Wire.ListenGracefully(options, application, stopping);

    /// <summary>The caller retains ownership of the stream and manages connection admission.</summary>
    public Task ServeConnectionAsync(Stream stream, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(stream);
        return Wire.RunAsync(stream, options, application, cancellationToken);
    }
}

// At most two nonblocking acquisitions. A saturated endpoint never takes a
// shared slot. Failed shared admission restores the local slot immediately.
internal sealed class EndpointSlots(int capacity, EndpointSlots? shared = null)
{
    int available = capacity;

    internal bool TryEnter()
    {
        int free = Volatile.Read(ref available);
        while (free > 0)
        {
            int observed = Interlocked.CompareExchange(ref available, free - 1, free);
            if (observed == free)
            {
                if (shared == null || shared.TryEnter()) return true;
                Interlocked.Increment(ref available);
                return false;
            }
            free = observed;
        }
        return false;
    }

    internal void Exit()
    {
        shared?.Exit();
        Interlocked.Increment(ref available);
    }
}
