using Microsoft.Win32.SafeHandles;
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

    /// <summary>The raw query including its leading question mark, or an empty span.</summary>
    [System.Text.Json.Serialization.JsonIgnore]
    public ReadOnlySpan<char> QuerySpan
    {
        get
        {
            int start = Target.IndexOf('?');
            return start < 0 ? default : Target.AsSpan(start);
        }
    }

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
    // Ordinary responses can be serialized without creating either list.
    // Concurrent readers must see the same instance. As before, finish all
    // mutations before submitting a response to the server.
    List<HttpField>? headers, trailers;
    public List<HttpField> Headers => LazyInitializer.EnsureInitialized(ref headers, static () => []);
    public List<HttpField> Trailers => LazyInitializer.EnsureInitialized(ref trailers, static () => []);
    internal int HeaderCount => headers?.Count ?? 0;
    internal int TrailerCount => trailers?.Count ?? 0;

    // A record copy used to share both list identities, even before the
    // first Add. Establish those identities on copy, comparison or hashing.
    // Reading a property must never change equality or a dictionary key.
    private HttpResponse(HttpResponse other)
    {
        StatusCode = other.StatusCode;
        Body = other.Body;
        source = other.source;
        kind = other.kind;
        generatedLength = other.generatedLength;
        headers = other.Headers;
        trailers = other.Trailers;
    }

    public bool Equals(HttpResponse? other) => ReferenceEquals(this, other) ||
        (other != null && StatusCode == other.StatusCode && Body.Equals(other.Body) &&
         Headers == other.Headers && Trailers == other.Trailers &&
         Equals(source, other.source) && generatedLength == other.generatedLength);

    public override int GetHashCode() =>
        HashCode.Combine(StatusCode, Body, Headers, Trailers, source, generatedLength);

    // Only the private constructors select the mode. A with-expression
    // cannot turn a producer into a memory response by changing Body.
    enum Kind : byte { Memory, Text, Fill, Stream, Duplex, Hints, Handoff, File }
    readonly Kind kind;
    readonly object? source;
    // Negative if unknown.
    readonly long generatedLength = -1;
    internal AsyncResponseBodyWriter? Producer =>
        kind == Kind.Stream ? (AsyncResponseBodyWriter)source! : null;
    internal DuplexResponseWriter? DuplexWriter =>
        kind == Kind.Duplex ? (DuplexResponseWriter)source! : null;

    private HttpResponse(int status, long? length, object source) : this(status)
    {
        kind = source switch
        {
            string => Kind.Text,
            ResponseBodyWriter => Kind.Fill,
            AsyncResponseBodyWriter => Kind.Stream,
            DuplexResponseWriter => Kind.Duplex,
            Func<CancellationToken, ValueTask<HttpResponse>> => Kind.Hints,
            Switch => Kind.Handoff,
            FileBody => Kind.File,
            _ => throw new ArgumentException("Unknown response source", nameof(source))
        };
        generatedLength = length ?? -1;
        this.source = source;
    }

    // #417, spec/CONNECTIONS.md. The server closes the file once, however the
    // exchange ends. Closing twice is harmless.
    internal sealed class FileBody(SafeFileHandle handle, long offset, bool leaveOpen)
    {
        internal SafeFileHandle Handle => handle;
        internal long Offset => offset;
        internal void Close() { if (!leaveOpen) handle.Dispose(); }
    }
    internal FileBody? FileContent => kind == Kind.File ? (FileBody)source! : null;

    internal sealed record Switch(bool Tunnel, ServerHandoffHandler Handler);
    internal Switch? Handoff => kind == Kind.Handoff ? (Switch)source! : null;

    /// <summary>Accept a CONNECT to the listener's configured destination.</summary>
    public static HttpResponse AcceptTunnel(ServerHandoffHandler handler) =>
        new(200, null, new Switch(true, handler ?? throw new ArgumentNullException(nameof(handler))));

    /// <summary>Accept the single protocol identified by HttpRequest.UpgradeProtocol.</summary>
    public static HttpResponse AcceptUpgrade(ServerHandoffHandler handler) =>
        new(101, null, new Switch(false, handler ?? throw new ArgumentNullException(nameof(handler))));

    internal Func<CancellationToken, ValueTask<HttpResponse>>? AfterHints =>
        kind == Kind.Hints ? (Func<CancellationToken, ValueTask<HttpResponse>>)source! : null;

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
    public long? ContentLength => kind == Kind.Memory ? Body.Length : generatedLength < 0 ? null : generatedLength;

    /// <summary>Produce the body asynchronously. Without a length the server frames each write as a chunk.</summary>
    public static HttpResponse Stream(AsyncResponseBodyWriter writer, long? contentLength = null, int statusCode = 200)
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

    /// <summary>Send part of an open regular file. On Linux the kernel sends it without copying it
    /// into the process. The server closes the file when the exchange ends, also after HEAD or a
    /// failure. With leaveOpen the application keeps it and can share it between responses.
    /// A file that is too short gives a 500, or an incomplete response if it shrinks later.
    /// Never open a path taken from a request without checking it.</summary>
    public static HttpResponse File(SafeFileHandle file, long offset, long contentLength, int statusCode = 200, bool leaveOpen = false)
    {
        ArgumentNullException.ThrowIfNull(file);
        ArgumentOutOfRangeException.ThrowIfNegative(offset);
        ArgumentOutOfRangeException.ThrowIfNegative(contentLength);
        ArgumentOutOfRangeException.ThrowIfGreaterThan(offset, long.MaxValue - contentLength);
        return new(statusCode, contentLength, new FileBody(file, offset, leaveOpen));
    }

    public static HttpResponse Text(string text, int statusCode = 200) =>
        new(statusCode, Encoding.UTF8.GetByteCount(text), text)
        {
            Headers = { new("Content-Type", "text/plain; charset=utf-8") }
        };

    internal bool GeneratesBody => kind != Kind.Memory;

    internal int Fill(Span<byte> destination)
    {
        if (source is string text) return Encoding.UTF8.GetBytes(text, destination);
        // The span comes from a shared pool. Even a callback that reports a
        // full count without initializing every byte must not expose old data.
        destination.Clear();
        return ((ResponseBodyWriter)source!)(destination);
    }
}
