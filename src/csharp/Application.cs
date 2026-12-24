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
        BodyPlan plan;
        ReadOnlyMemory<byte> data;
        try
        {
            lifetime.CancelAfter(options.HandlerTimeout);
            var response = await application!(request, token).AsTask().WaitAsync(token);
            data = response.Body;
            plan = PlanResponse(response.StatusCode, data.Length, request.Method == "HEAD");
            if (plan == BodyPlan.Reject)
                throw new InvalidDataException();
            head = SerializeHead(response.StatusCode, response.Headers, data.Length, close, plan);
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
        if (plan == BodyPlan.Content && !data.IsEmpty)
            await transport.WriteAsync(data, token);
        return !close;
    }

    enum BodyPlan : byte { Reject, NoLength, LengthOnly, Content }

    // RFC 9110 §§8.6, 9.3.2. HEAD can advertise a representation without
    // sending it. A persistent 205 needs explicit framing (RFC 9112 §6.3).
    static BodyPlan PlanResponse(int status, int size, bool head)
    {
        if (status < 200 || status > 599)
            return BodyPlan.Reject;
        if (status == 204 || status == 304)
            return size == 0 ? BodyPlan.NoLength : BodyPlan.Reject;
        if (status == 205)
            return size == 0 ? BodyPlan.LengthOnly : BodyPlan.Reject;
        return head ? BodyPlan.LengthOnly : BodyPlan.Content;
    }

    // RFC 9110 §§5.4, 6.6.1 and 8.6. Reserve Date once and count
    // Content-Length even if it is zero or the request was HEAD.
    static int ResponseCapacity(bool close, bool length) =>
        Limits.Fields - 1 - (close ? 1 : 0) - (length ? 1 : 0);

    // RFC 9112 §5. Accepted strings are ASCII, so character counts equal
    // wire octets. Reserve the colon and space even when the value is empty.
    static bool FieldFits(int name, int value) =>
        name > 0 && name <= Limits.LineBytes - 2 && value <= Limits.LineBytes - 2 - name;

    static string SerializeHead(int status, List<HttpField> headers, int size, bool close, BodyPlan plan)
    {
        var head = new StringBuilder(Start(status, close));
        bool length = plan is BodyPlan.LengthOnly or BodyPlan.Content;
        int remaining = ResponseCapacity(close, length);
        foreach (var (name, value) in headers)
        {
            if (remaining-- == 0 || name is null || value is null ||
                !FieldFits(name.Length, value.Length) ||
                !name.All(Token) || value.Any(c => c != '\t' && (c < ' ' || c > '~')))
                throw new InvalidDataException();
            // Host and Expect are reserved by the buffered API (spec/SECTIONS.md).
            if (name.ToLowerInvariant() is "host" or "expect" or "content-length" or "transfer-encoding" or "connection"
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
