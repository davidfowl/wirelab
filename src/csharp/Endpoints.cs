using System;
using System.Collections.Generic;
using System.IO;
using System.Net.Sockets;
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
    delegate ServerApplication BindHandler(ServerOptions options, int limit, RequestConcurrencyBudget? slots);
    readonly BindHandler bind;
    readonly int? bodyLimit;
    readonly int? concurrency;

    Endpoint(string method, string path, HeaderProjection headers, int? maxBodyBytes,
        int? maxConcurrentRequests, BindHandler bind)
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
        this.bind = bind;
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
            (options, limit, slots) => new BufferedApplication(
                (request, token) => handler(new ProjectedRequest(request, headers), token), options)
                { Projection = headers, BodyLimit = limit, Slots = slots });
    }

    /// <summary>Validate field multiplicity before admission and Continue.
    /// Invoke the synchronous handler with borrowed buffered content.</summary>
    public static Endpoint Borrowed(string method, string path, EndpointField field, BorrowedRequestHandler handler,
        int? maxBodyBytes = null, int? maxConcurrentRequests = null)
    {
        ArgumentNullException.ThrowIfNull(field);
        ArgumentNullException.ThrowIfNull(handler);
        return new(method, path, field.Projection, maxBodyBytes, maxConcurrentRequests,
            (options, limit, slots) => new BorrowedApplication(handler, field, options)
                { Projection = field.Projection, BodyLimit = limit, Slots = slots });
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
        return new(method, path, headers, maxBodyBytes, maxConcurrentRequests,
            (options, limit, slots) => new StreamingApplication(
                (request, body, token) => handler(new ProjectedRequest(request, headers), body, token), options)
                { Projection = headers, BodyLimit = limit, Slots = slots });
    }

    internal ServerApplication Bind(ServerOptions options, RequestConcurrencyBudget? shared)
    {
        int limit = Math.Min(options.MaxBodyBytes, bodyLimit ?? options.MaxBodyBytes);
        var slots = concurrency is int count ? new RequestConcurrencyBudget(count, shared) : shared;
        return bind(options, limit, slots);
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
        var shared = maxConcurrentRequests is int count
            ? new RequestConcurrencyBudget(count, options.RequestConcurrency)
            : options.RequestConcurrency;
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

    /// <summary>Borrow a listening TCP socket. Cancellation stops active work.
    /// The host keeps the socket and its unaccepted queue.</summary>
    public Task ListenAsync(Socket listener, CancellationToken cancellationToken) =>
        Wire.Listen(options, application, cancellationToken, HttpServer.RequireListener(listener));

    /// <summary>Stop accepting on cancellation and drain admitted exchanges.
    /// All listeners on this plan share the same admission limits.</summary>
    public Task<ShutdownResult> ListenGracefullyAsync(Socket listener, CancellationToken stopping) =>
        Wire.ListenGracefully(options, application, stopping, HttpServer.RequireListener(listener));

    /// <summary>Relinquish the borrowed listener on stopAccepting. Existing peers
    /// may submit work until stopping or handoverTimeout starts graceful shutdown.
    /// A racing accept can still belong to this invocation. See spec/ACTIVATION.md.</summary>
    public Task<ShutdownResult> ListenGracefullyAsync(Socket listener, CancellationToken stopAccepting,
        TimeSpan handoverTimeout, CancellationToken stopping) =>
        Wire.ListenWithHandover(options, application, HttpServer.RequireListener(listener),
            stopAccepting, handoverTimeout, stopping);

    /// <summary>The caller retains ownership of the stream and manages connection admission.</summary>
    public Task ServeConnectionAsync(Stream stream, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(stream);
        return Wire.RunAsync(stream, options, application, cancellationToken);
    }
}

/// <summary>Limits admitted requests across listeners, endpoint plans and hosted
/// connections sharing this instance. Includes requests without a body and
/// application tasks still running after cancellation.</summary>
public sealed class RequestConcurrencyBudget
{
    readonly RequestConcurrencyBudget? shared;
    int available;

    public RequestConcurrencyBudget(int capacity) : this(capacity, null) { }

    internal RequestConcurrencyBudget(int capacity, RequestConcurrencyBudget? shared)
    {
        ArgumentOutOfRangeException.ThrowIfNegativeOrZero(capacity);
        Capacity = available = capacity;
        this.shared = shared;
    }

    public int Capacity { get; }

    /// <summary>Free requests at one instant. Only admission reserves capacity.</summary>
    public int Available => Volatile.Read(ref available);

    // #453, spec/CONNECTIONS.md. Acquire from route to plan to host. No
    // waiter queues here. A refusal rolls back every narrower reservation.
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
