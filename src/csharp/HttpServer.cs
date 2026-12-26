using System;
using System.Collections.Generic;
using System.IO;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

/// <summary>Immutable selection of initial fields. All fields are validated.
/// Repeated occurrences are returned separately in wire order.</summary>
public sealed class HeaderProjection
{
    readonly string[] names;
    public static HeaderProjection None { get; } = new([]);

    private HeaderProjection(string[] names) => this.names = names;

    public static HeaderProjection Select(params string[] names)
    {
        ArgumentNullException.ThrowIfNull(names);
        if (names.Length == 0) return None;
        if (names.Length > Limits.Fields) throw new ArgumentOutOfRangeException(nameof(names));
        var selected = new HashSet<string>(StringComparer.Ordinal);
        int budget = Limits.SectionBytes;
        foreach (string name in names)
        {
            if (!Wire.ValidHeaderName(name) || (budget -= name.Length + 3) < 0 || !selected.Add(name.ToLowerInvariant()))
                throw new ArgumentException("Expected distinct ASCII field names within section limits.", nameof(names));
        }
        return new([.. selected]);
    }

    internal string Require(string name)
    {
        ArgumentNullException.ThrowIfNull(name);
        foreach (var candidate in names)
            if (Ascii.EqualsIgnoreCase(name, candidate)) return candidate;
        throw new ArgumentException("Header outside projection.", nameof(name));
    }

    internal string? Match(ReadOnlySpan<byte> name)
    {
        foreach (var candidate in names)
            if (Ascii.EqualsIgnoreCase(name, candidate)) return candidate;
        return null;
    }
}

/// <summary>Buffered request with only the explicitly selected initial fields.
/// All data is independently owned. Trailers remain a separate, complete section.</summary>
public readonly struct ProjectedRequest
{
    readonly HttpRequest request;
    readonly HeaderProjection projection;
    internal ProjectedRequest(HttpRequest request, HeaderProjection projection)
    {
        this.request = request;
        this.projection = projection;
    }

    /// <summary>Enumerate every occurrence, including empty values, in wire order.
    /// An undeclared name throws. A declared but absent name yields no values.</summary>
    public HeaderValues Values(string name) => new(request.Headers, projection.Require(name));

    public struct HeaderValues
    {
        readonly IReadOnlyList<HttpField> fields;
        readonly string name;
        int index;
        internal HeaderValues(IReadOnlyList<HttpField> fields, string name)
        {
            this.fields = fields;
            this.name = name;
            index = -1;
        }

        public readonly HeaderValues GetEnumerator() => new(fields, name);
        public readonly string Current => fields[index].Value;
        public bool MoveNext()
        {
            while (++index < fields.Count)
                if (fields[index].Name == name) return true;
            return false;
        }
    }

    public string Method => request.Method;
    public string Target => request.Target;
    public string Path => request.Path;
    public string Authority => request.Authority;
    public string? UpgradeProtocol => request.UpgradeProtocol;
    public ReadOnlySpan<char> QuerySpan => request.QuerySpan;
    public IReadOnlyList<HttpField> SelectedHeaders => request.Headers;
    public ReadOnlyMemory<byte> Body => request.Body;
    public IReadOnlyList<HttpField> Trailers => request.Trailers;
}

public delegate ValueTask<HttpResponse> ProjectedRequestHandler(ProjectedRequest request, CancellationToken cancellationToken);

public delegate ValueTask<HttpResponse> RequestHandler(HttpRequest request, CancellationToken cancellationToken);

/// <summary>Read decoded content from body. The buffered Body and Trailers on request are empty.</summary>
public delegate ValueTask<HttpResponse> StreamingRequestHandler(HttpRequest request, HttpRequestBody body,
    CancellationToken cancellationToken);

/// <summary>Whether all connection slots exited before the shutdown deadline.</summary>
public enum ShutdownResult { Drained, TimedOut }

public static class HttpServer
{
    /// <summary>Serve buffered requests with a fixed initial field selection.</summary>
    public static Task ListenProjectedAsync(ServerOptions options, HeaderProjection projection,
        ProjectedRequestHandler handler, CancellationToken cancellationToken = default) =>
        Wire.Listen(options, Projected(options, projection, handler), cancellationToken);

    /// <summary>Borrow the stream for a sequence of buffered projected requests.</summary>
    public static Task ServeProjectedConnectionAsync(Stream stream, ServerOptions options, HeaderProjection projection,
        ProjectedRequestHandler handler, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(stream);
        return Wire.RunAsync(stream, options, Projected(options, projection, handler), cancellationToken);
    }

    static Func<ServerApplication> Projected(ServerOptions options, HeaderProjection projection,
        ProjectedRequestHandler handler)
    {
        ArgumentNullException.ThrowIfNull(projection);
        ArgumentNullException.ThrowIfNull(handler);
        return Buffered(options, (request, token) => handler(new ProjectedRequest(request, projection), token), projection: projection);
    }

    public static Task ListenAsync(ServerOptions options, RequestHandler handler, CancellationToken cancellationToken = default) =>
        Wire.Listen(options, Buffered(options, handler), cancellationToken);

    /// <summary>Stop accepting work on cancellation. Allow admitted exchanges to
    /// finish until ShutdownTimeout, then cancel their I/O and application tokens.</summary>
    public static Task<ShutdownResult> ListenGracefullyAsync(ServerOptions options, RequestHandler handler,
        CancellationToken stopping) =>
        Wire.ListenGracefully(options, Buffered(options, handler), stopping);

    /// <summary>Borrow a listening TCP socket until the task finishes. The host
    /// retains ownership of the listener and its unaccepted queue.</summary>
    public static Task ListenAsync(Socket listener, ServerOptions options, RequestHandler handler,
        CancellationToken cancellationToken = default) =>
        Wire.Listen(options, Buffered(options, handler, bind: false), cancellationToken, RequireListener(listener));

    /// <summary>Stop accepting and drain admitted exchanges without closing the host's listener.</summary>
    public static Task<ShutdownResult> ListenGracefullyAsync(Socket listener, ServerOptions options,
        RequestHandler handler, CancellationToken stopping) =>
        Wire.ListenGracefully(options, Buffered(options, handler, bind: false), stopping, RequireListener(listener));

    // The caller owns the duplex stream and closes it when this task completes.
    public static Task ServeConnectionAsync(Stream stream, ServerOptions options, RequestHandler handler,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(stream);
        return Wire.RunAsync(stream, options, Buffered(options, handler), cancellationToken);
    }

    /// <summary>Dispatch after the head. Returning with unread content closes the connection.</summary>
    public static Task ListenAsync(ServerOptions options, StreamingRequestHandler handler,
        CancellationToken cancellationToken = default) =>
        Wire.Listen(options, Streaming(options, handler), cancellationToken);

    public static Task<ShutdownResult> ListenGracefullyAsync(ServerOptions options, StreamingRequestHandler handler,
        CancellationToken stopping) =>
        Wire.ListenGracefully(options, Streaming(options, handler), stopping);

    /// <summary>Stream uploads on a listening TCP socket borrowed from the host.</summary>
    public static Task ListenAsync(Socket listener, ServerOptions options, StreamingRequestHandler handler,
        CancellationToken cancellationToken = default) =>
        Wire.Listen(options, Streaming(options, handler, bind: false), cancellationToken, RequireListener(listener));

    /// <summary>Stream uploads and drain on stop. The host keeps the listener and its queue.</summary>
    public static Task<ShutdownResult> ListenGracefullyAsync(Socket listener, ServerOptions options,
        StreamingRequestHandler handler, CancellationToken stopping) =>
        Wire.ListenGracefully(options, Streaming(options, handler, bind: false), stopping, RequireListener(listener));

    public static Task ServeConnectionAsync(Stream stream, ServerOptions options, StreamingRequestHandler handler,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(stream);
        return Wire.RunAsync(stream, options, Streaming(options, handler), cancellationToken);
    }

    static Socket RequireListener(Socket listener)
    {
        ArgumentNullException.ThrowIfNull(listener);
        if (listener.SocketType != SocketType.Stream || listener.ProtocolType != ProtocolType.Tcp ||
            (int)listener.GetSocketOption(SocketOptionLevel.Socket, SocketOptionName.AcceptConnection)! == 0)
            throw new ArgumentException("Expected a listening TCP socket.", nameof(listener));
        return listener;
    }

    static Func<ServerApplication> Buffered(ServerOptions options, RequestHandler handler, bool bind = true,
        HeaderProjection? projection = null)
    {
        ArgumentNullException.ThrowIfNull(options);
        ArgumentNullException.ThrowIfNull(handler);
        options.Validate(bind);
        var application = new BufferedApplication(handler, options) { Projection = projection };
        return () => application;
    }

    static Func<ServerApplication> Streaming(ServerOptions options, StreamingRequestHandler handler, bool bind = true)
    {
        ArgumentNullException.ThrowIfNull(options);
        ArgumentNullException.ThrowIfNull(handler);
        options.Validate(bind);
        var application = new StreamingApplication(handler, options);
        return () => application;
    }
}
