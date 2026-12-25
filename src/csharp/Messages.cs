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
    /// <summary>The configured protocol if this GET can switch. The handler still decides whether to accept.</summary>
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

public sealed record HttpResponse(int StatusCode, ReadOnlyMemory<byte> Body = default)
{
    public List<HttpField> Headers { get; } = [];

    /// <summary>Optional ordered metadata, sent only when the peer accepts trailers.</summary>
    public List<HttpField> Trailers { get; } = [];

    readonly object? source;
    readonly int? generatedLength;
    internal AsyncResponseBodyWriter? Producer => source as AsyncResponseBodyWriter;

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

    /// <summary>Send a 103 with a Link field. The server flushes this head before invoking next.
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
