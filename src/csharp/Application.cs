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

    async Task<bool> DispatchAsync(HttpRequest request, bool close, bool nominated, bool willing,
        CancellationTokenSource lifetime)
    {
        string head, end;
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
            bool chunked = UseTrailers(plan, nominated, willing, response.Trailers.Count != 0);
            (head, end) = SerializeEnvelope(response, close, plan, chunked);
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
        if (end.Length != 0) await Write(end);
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

    // RFC 9110 §10.1.4 and RFC 9112 §§6.3, 7.4. The TE offer and its
    // Connection nomination are separate, and HEAD can never send chunks.
    static bool UseTrailers(BodyPlan plan, bool nominated, bool willing, bool supplied) =>
        plan == BodyPlan.Content && nominated && willing && supplied;

    static void AppendField(StringBuilder section, string name, string value)
    {
        if (name is null || value is null || !FieldFits(name.Length, value.Length) ||
            !name.All(Token) || value.Any(c => c != '\t' && (c < ' ' || c > '~')))
            throw new InvalidDataException();
        section.Append(name).Append(": ").Append(value).Append("\r\n");
        if (section.Length > Limits.SectionBytes) throw new InvalidDataException();
    }

    // RFC 9110 §§5.3, 6.6.2. The byte-level declaration proof depends
    // on this exact append, including the absence of a leading comma.
    static void AppendDeclaredName(StringBuilder declaration, string name)
    {
        if (declaration.Length > 0) declaration.Append(", ");
        declaration.Append(name);
    }

    // RFC 9110 §§6.5.1, 6.6.2. Preserve every occurrence but declare
    // each name only once. Stage even omitted metadata for validation.
    static (string Declaration, string Block) SerializeTrailers(List<HttpField> trailers)
    {
        if (trailers.Count > Limits.Fields) throw new InvalidDataException();
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var declaration = new StringBuilder();
        var block = new StringBuilder();
        foreach (var (name, value) in trailers)
        {
            AppendField(block, name, value);
            if (!(name.Length > 2 && name.StartsWith("x-", StringComparison.OrdinalIgnoreCase)) &&
                name.ToLowerInvariant() is not ("content-digest" or "repr-digest" or "server-timing"))
                throw new InvalidDataException();
            if (names.Add(name)) AppendDeclaredName(declaration, name);
        }
        block.Append("\r\n");
        if (!FieldFits("Trailer".Length, declaration.Length) || block.Length > Limits.SectionBytes)
            throw new InvalidDataException();
        return (declaration.ToString(), block.ToString());
    }

    static (string Head, string End) SerializeEnvelope(HttpResponse response, bool close,
        BodyPlan plan, bool chunked)
    {
        int size = response.Body.Length;
        var head = new StringBuilder(Start(response.StatusCode, close));
        bool length = plan is BodyPlan.LengthOnly or BodyPlan.Content;
        // Transfer-Encoding takes the length slot. Trailer costs one more.
        int slots = ResponseCapacity(close, length) - (chunked ? 1 : 0);
        if (response.Headers.Count > slots) throw new InvalidDataException();
        foreach (var (name, value) in response.Headers)
        {
            AppendField(head, name, value);
            if (name.ToLowerInvariant() is "host" or "expect" or "content-length" or "transfer-encoding" or "connection"
                or "trailer" or "upgrade" or "date" or "keep-alive" or "te" or "proxy-connection")
                throw new InvalidDataException();
        }
        string end = "";
        if (response.Trailers.Count != 0)
        {
            var (declaration, block) = SerializeTrailers(response.Trailers);
            if (chunked)
            {
                head.Append("Transfer-Encoding: chunked\r\n");
                AppendField(head, "Trailer", declaration);
                end = (size == 0 ? "0\r\n" : "\r\n0\r\n") + block;
            }
        }
        if (!chunked && length) head.Append("Content-Length: ").Append(size).Append("\r\n");
        head.Append("\r\n");
        if (head.Length > Limits.SectionBytes) throw new InvalidDataException();
        // RFC 9112 §7.1. The size line is body framing. Empty content
        // begins at the terminal zero already in the staged suffix.
        if (chunked && size > 0) head.Append($"{size:x}\r\n");
        return (head.ToString(), end);
    }
}
