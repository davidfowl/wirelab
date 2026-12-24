using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

public delegate ValueTask<HttpResponse> RequestHandler(HttpRequest request, CancellationToken cancellationToken);

/// <summary>Read decoded content from body. The buffered Body and Trailers on request are empty.</summary>
public delegate ValueTask<HttpResponse> StreamingRequestHandler(HttpRequest request, HttpRequestBody body,
    CancellationToken cancellationToken);

/// <summary>Whether all connection slots exited before the shutdown deadline.</summary>
public enum ShutdownResult { Drained, TimedOut }

public static class HttpServer
{
    public static Task ListenAsync(ServerOptions options, RequestHandler handler, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(options);
        ArgumentNullException.ThrowIfNull(handler);
        options.Validate();
        var application = new BufferedApplication(handler, options);
        return Wire.Listen(options, () => application, cancellationToken);
    }

    /// <summary>Stop accepting work on cancellation. Allow admitted exchanges to
    /// finish until ShutdownTimeout, then cancel their I/O and application tokens.</summary>
    public static Task<ShutdownResult> ListenGracefullyAsync(ServerOptions options, RequestHandler handler,
        CancellationToken stopping)
    {
        ArgumentNullException.ThrowIfNull(options);
        ArgumentNullException.ThrowIfNull(handler);
        options.Validate();
        var application = new BufferedApplication(handler, options);
        return Wire.ListenGracefully(options, () => application, stopping);
    }

    // The caller owns the duplex stream and closes it when this task completes.
    public static Task ServeConnectionAsync(Stream stream, ServerOptions options, RequestHandler handler,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(stream);
        ArgumentNullException.ThrowIfNull(handler);
        ArgumentNullException.ThrowIfNull(options);
        options.Validate();
        var application = new BufferedApplication(handler, options);
        return Wire.RunAsync(stream, options, () => application, cancellationToken);
    }

    /// <summary>Dispatch after the head. Returning with unread content closes the connection.</summary>
    public static Task ListenAsync(ServerOptions options, StreamingRequestHandler handler,
        CancellationToken cancellationToken = default) =>
        Wire.Listen(options, Streaming(options, handler), cancellationToken);

    public static Task<ShutdownResult> ListenGracefullyAsync(ServerOptions options, StreamingRequestHandler handler,
        CancellationToken stopping) =>
        Wire.ListenGracefully(options, Streaming(options, handler), stopping);

    public static Task ServeConnectionAsync(Stream stream, ServerOptions options, StreamingRequestHandler handler,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(stream);
        return Wire.RunAsync(stream, options, Streaming(options, handler), cancellationToken);
    }

    static Func<ServerApplication> Streaming(ServerOptions options, StreamingRequestHandler handler)
    {
        ArgumentNullException.ThrowIfNull(options);
        ArgumentNullException.ThrowIfNull(handler);
        options.Validate();
        var application = new StreamingApplication(handler, options);
        return () => application;
    }
}
