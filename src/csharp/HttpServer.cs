using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

public delegate ValueTask<HttpResponse> RequestHandler(HttpRequest request, CancellationToken cancellationToken);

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
