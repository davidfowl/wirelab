using System;
using System.IO;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;
using Http11;

sealed partial class Wire
{
    internal static bool ClientAuthority(string authority) =>
        authority.Length <= Limits.LineBytes - "Host: ".Length && Host(authority);

    internal void PrepareRequest(string authority, ClientRequest request)
    {
        var method = request.Method;
        var path = request.Target;
        if (string.IsNullOrEmpty(method) || method is "CONNECT" || string.IsNullOrEmpty(path) ||
            (long)method.Length + path.Length + "  HTTP/1.1".Length > Limits.LineBytes ||
            !(path.StartsWith('/') && Component(path, true) || path == "*" && method == "OPTIONS"))
            throw new InvalidDataException("Invalid or unsupported request line");
        foreach (char c in method) if (!Token(c)) throw new InvalidDataException("Invalid method");
        int length = request.Body.Length;
        if (length > Limit || length > 0 && method is "GET" or "HEAD" or "TRACE" or "DELETE" or "OPTIONS")
            throw new InvalidDataException("Unsupported request body");
        bool sized = length != 0 || method is "POST" or "PUT" or "PATCH";
        if (request.Headers.Count > Limits.Fields - (sized ? 2 : 1))
            throw new InvalidDataException("Too many fields");

        // RFC 9112 §§3.2 and 6.3. Own Host and framing. Validate the entire
        // section before sending even the first byte of the request line.
        output.AsciiText(method);
        output.Append(" "u8);
        output.AsciiText(path);
        output.Append(" HTTP/1.1\r\n"u8);
        output.Field("Host", authority, 0);
        foreach (var (name, value) in request.Headers)
        {
            if (ReservedHeaders.Contains(name) && !string.Equals(name, "date", StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("Reserved request field");
            output.Field(name, value, 0);
        }
        if (sized)
        {
            output.Append("Content-Length: "u8);
            output.Number(length);
            output.Append("\r\n"u8);
        }
        output.Append("\r\n"u8);
        if (output.Count > Limits.SectionBytes) throw new InvalidDataException("Request head too large");
    }

    static bool StopUpload(int status, bool writing) => writing && status >= 400;

    internal async Task<(ClientResponse Response, bool Reusable)> ExchangeAsync(ClientRequest request, int remaining)
    {
        await transport.WriteAsync(output.Written, token);
        if (request.Body.IsEmpty)
        {
            await transport.FlushAsync(token);
            return await ReadClientReplyAsync(request.Method, remaining, null);
        }

        using var upload = CancellationTokenSource.CreateLinkedTokenSource(token);
        var writer = WriteClientBodyAsync(request.Body, upload.Token);
        if (writer.IsCompleted)
        {
            await writer;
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
            catch (Exception e) when (abandon && e is IOException or OperationCanceledException or ObjectDisposedException)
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

    async Task<(ClientResponse Response, bool Reusable)> ReadClientReplyAsync(
        string method, int remaining, CancellationTokenSource? upload)
    {
        responseFields = [];
        while (true)
        {
            // RFC 9112 §9.2. Keep the method outstanding across every 1xx.
            var (status, mode, size, close) = await Head(method == "HEAD");
            if (status < 200)
            {
                if (remaining-- == 0) throw new InvalidDataException("Too many interim responses");
                continue;
            }
            // RFC 9112 §9.5. Stop at the error head. The peer may wait for
            // FIN before sending content. A general Stream has no half-close.
            if (StopUpload(status, upload != null))
            {
                close = true;
                upload!.Cancel();
                if (transport is NetworkStream network)
                {
                    try { network.Socket.Shutdown(SocketShutdown.Send); }
                    catch (SocketException) { } // The peer may have closed.
                }
            }
            using var stage = new BodyBuffer();
            var trailers = await Pump(mode, size, stage);
            if (!MayPublish(status, stage.Length)) throw new InvalidDataException("Content on 205");
            // RFC 9110 §6.5.1. Never merge a trailer into the head. An
            // unsolicited suffix has no outstanding request and prevents reuse.
            var result = new ClientResponse(status, responseFields, stage.Retain(),
                Array.ConvertAll(trailers, t => new HttpField(t.Name, t.Value)));
            return (result, !close && pos == end);
        }
    }
}
