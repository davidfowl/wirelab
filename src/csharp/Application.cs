using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Http11;

sealed partial class Wire
{
    readonly ServerOptions options = new();
    readonly RequestHandler? application;

    Wire(Stream stream, CancellationToken cancellation, ServerOptions settings, RequestHandler? handler)
        : this(stream, cancellation)
    {
        options = settings;
        application = handler;
    }

    internal static async Task RunAsync(Stream stream, ServerOptions settings, RequestHandler? handler,
        CancellationToken cancellation)
    {
        using var lifetime = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
        var connection = new Wire(stream, lifetime.Token, settings, handler);
        try { await connection.Session(lifetime); }
        catch (EndOfStreamException) { }
    }

    async Task<bool> DispatchAsync(HttpRequest request, bool close, CancellationTokenSource lifetime)
    {
        string head;
        ReadOnlyMemory<byte> data;
        try
        {
            lifetime.CancelAfter(options.HandlerTimeout);
            var response = await application!(request, token).AsTask().WaitAsync(token);
            data = response.Body;
            head = SerializeHead(response.StatusCode, response.Headers, data.Length, close);
        }
        catch (Exception)
        {
            token.ThrowIfCancellationRequested();
            // No part of the response has been committed.
            lifetime.CancelAfter(options.WriteTimeout);
            await Write(Start(500, true) + "Content-Length: 0\r\n\r\n");
            return false;
        }

        lifetime.CancelAfter(options.WriteTimeout);
        await Write(head);
        if (request.Method != "HEAD" && !data.IsEmpty)
            await transport.WriteAsync(data, token);
        return !close;
    }

    static string SerializeHead(int status, List<HttpField> headers, int size, bool close)
    {
        if (status is < 200 or > 599 || (status is 204 or 205 or 304 && size != 0))
            throw new InvalidDataException();
        var head = new StringBuilder(Start(status, close));
        // RFC 9110 §8.6 forbids Content-Length on 204 and constrains it on 304.
        // We omit it on both. A persistent 205 gets an explicit zero so the peer
        // can locate the next response (RFC 9112 §6.3, evidence/RESET.md).
        bool length = status is not (204 or 304);
        int fields = 1 + (close ? 1 : 0) + (length ? 1 : 0);
        foreach (var (name, value) in headers)
        {
            if (++fields > Limits.Fields || string.IsNullOrEmpty(name) || value is null ||
                (long)name.Length + value.Length + 2 > Limits.LineBytes ||
                !name.All(Token) || value.Any(c => c != '\t' && (c < ' ' || c > '~')))
                throw new InvalidDataException();
            if (name.ToLowerInvariant() is "content-length" or "transfer-encoding" or "connection"
                or "trailer" or "upgrade" or "date" or "keep-alive" or "te" or "proxy-connection")
                throw new InvalidDataException();
            head.Append(name).Append(": ").Append(value).Append("\r\n");
            if (head.Length > Limits.SectionBytes) throw new InvalidDataException();
        }
        if (length) head.Append("Content-Length: ").Append(size).Append("\r\n");
        head.Append("\r\n");
        if (head.Length > Limits.SectionBytes) throw new InvalidDataException();
        return head.ToString();
    }
}
