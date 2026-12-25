using System;
using System.IO;
using System.Net.Sockets;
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

    static Func<ServerApplication> Buffered(ServerOptions options, RequestHandler handler, bool bind = true)
    {
        ArgumentNullException.ThrowIfNull(options);
        ArgumentNullException.ThrowIfNull(handler);
        options.Validate(bind);
        var application = new BufferedApplication(handler, options);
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
