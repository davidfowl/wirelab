using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

public delegate ValueTask<HttpResponse> RequestHandler(HttpRequest request, CancellationToken cancellationToken);

/// <summary>Whether all connection slots exited before the shutdown deadline.</summary>
public enum ShutdownResult { Drained, TimedOut }

public static class HttpServer
{
    public static Task ListenAsync(ServerOptions options, RequestHandler handler, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(options);
        ArgumentNullException.ThrowIfNull(handler);
        options.Validate();
        var application = new BufferedApplication(handler, options.MaxBufferedBodyBytes);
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
        var application = new BufferedApplication(handler, options.MaxBufferedBodyBytes);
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
        var application = new BufferedApplication(handler, options.MaxBufferedBodyBytes);
        return Wire.RunAsync(stream, options, () => application, cancellationToken);
    }
}
