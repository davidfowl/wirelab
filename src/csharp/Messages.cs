using System;
using System.Collections.Generic;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

public readonly record struct HttpField(string Name, string Value);

public sealed record HttpRequest(
    string Method, string Target, string Path, string Authority,
    IReadOnlyList<HttpField> Headers, ReadOnlyMemory<byte> Body, IReadOnlyList<HttpField> Trailers)
{
    /// <summary>The selected Upgrade offer, if any. Finish reading or draining the entire
    /// request before accepting it. The handler can always decline.</summary>
    public string? UpgradeProtocol { get; internal init; }

    public string QueryString
    {
        get
        {
            int start = Target.IndexOf('?');
            return start < 0 ? "" : Target[start..];
        }
    }
}

/// <summary>Fill the supplied span synchronously and return the number of bytes written.</summary>
public delegate int ResponseBodyWriter(Span<byte> destination);

/// <summary>Write sequentially until the response is complete, observing the write deadline.</summary>
public delegate ValueTask AsyncResponseBodyWriter(HttpResponseBody body, CancellationToken cancellationToken);

/// <summary>Read the rest of this request while producing a chunked response.
/// One read and one write or flush may be in flight together. Await both before returning.</summary>
public delegate ValueTask DuplexResponseWriter(HttpRequestBody input, HttpResponseBody output, CancellationToken cancellationToken);

public sealed record HttpResponse(int StatusCode, ReadOnlyMemory<byte> Body = default)
{
    public List<HttpField> Headers { get; } = [];

    /// <summary>Optional ordered metadata, sent only when the peer accepts trailers.</summary>
    public List<HttpField> Trailers { get; } = [];

    readonly object? source;
    readonly int? generatedLength;
    internal AsyncResponseBodyWriter? Producer => source as AsyncResponseBodyWriter;

    internal DuplexResponseWriter? DuplexWriter => source as DuplexResponseWriter;

    private HttpResponse(int status, int? length, object source) : this(status)
    {
        generatedLength = length;
        this.source = source;
    }

    internal sealed record Switch(bool Tunnel, ServerHandoffHandler Handler);
    internal Switch? Handoff => source as Switch;

    /// <summary>Accept a CONNECT to the listener's configured destination.</summary>
    public static HttpResponse AcceptTunnel(ServerHandoffHandler handler) =>
        new(200, null, new Switch(true, handler ?? throw new ArgumentNullException(nameof(handler))));

    /// <summary>Accept the single protocol identified by HttpRequest.UpgradeProtocol.</summary>
    public static HttpResponse AcceptUpgrade(ServerHandoffHandler handler) =>
        new(101, null, new Switch(false, handler ?? throw new ArgumentNullException(nameof(handler))));

    internal Func<CancellationToken, ValueTask<HttpResponse>>? AfterHints =>
        source as Func<CancellationToken, ValueTask<HttpResponse>>;

    /// <summary>Send a 103 with a Link field. For HTTP/1.1 the server flushes this head before invoking next.
    /// HTTP/1.0 suppresses the head but still invokes next and consumes one interim slot.
    /// Add other Link fields to Headers if needed. Return another hint or a final response from next.
    /// All hints, continuations and the final response share one write deadline.</summary>
    public static HttpResponse EarlyHints(string link, Func<CancellationToken, ValueTask<HttpResponse>> next)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(link);
        ArgumentNullException.ThrowIfNull(next);
        return new(103, null, next) { Headers = { new("Link", link) } };
    }

    /// <summary>Representation length in bytes, or null for an unknown-length stream.</summary>
    public int? ContentLength => source is null ? Body.Length : generatedLength;

    /// <summary>Produce the body asynchronously. Without a length the server frames each write as a chunk.</summary>
    public static HttpResponse Stream(AsyncResponseBodyWriter writer, int? contentLength = null, int statusCode = 200)
    {
        ArgumentNullException.ThrowIfNull(writer);
        if (contentLength < 0) throw new ArgumentOutOfRangeException(nameof(contentLength));
        return new(statusCode, contentLength, writer);
    }

    /// <summary>Return directly from a streaming request handler. The server flushes the head,
    /// then gives the writer a new reader at the current position. Read or drain through the
    /// end of the request to complete the response. HEAD and CONNECT are excluded.</summary>
    public static HttpResponse Duplex(DuplexResponseWriter writer, int statusCode = 200)
    {
        ArgumentNullException.ThrowIfNull(writer);
        if (statusCode is < 200 or > 599 or 204 or 205 or 304)
            throw new ArgumentOutOfRangeException(nameof(statusCode));
        return new(statusCode, null, writer);
    }

    /// <summary>Write directly into the final wire buffer. HEAD skips the callback.</summary>
    public static HttpResponse Write(int contentLength, ResponseBodyWriter writer, int statusCode = 200)
    {
        ArgumentNullException.ThrowIfNull(writer);
        ArgumentOutOfRangeException.ThrowIfNegative(contentLength);
        return new(statusCode, contentLength, writer);
    }

    public static HttpResponse Text(string text, int statusCode = 200) =>
        new(statusCode, Encoding.UTF8.GetByteCount(text), text)
        {
            Headers = { new("Content-Type", "text/plain; charset=utf-8") }
        };

    internal bool GeneratesBody => source != null;

    internal int Fill(Span<byte> destination)
    {
        if (source is string text) return Encoding.UTF8.GetBytes(text, destination);
        // The span comes from a shared pool. Even a callback that reports a
        // full count without initializing every byte must not expose old data.
        destination.Clear();
        return ((ResponseBodyWriter)source!)(destination);
    }
}
