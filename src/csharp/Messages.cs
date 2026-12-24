using System;
using System.Collections.Generic;
using System.Text;

namespace Http11;

public readonly record struct HttpField(string Name, string Value);

public sealed record HttpRequest(
    string Method, string Target, string Path, string Authority,
    IReadOnlyList<HttpField> Headers, ReadOnlyMemory<byte> Body, IReadOnlyList<HttpField> Trailers)
{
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

public sealed record HttpResponse(int StatusCode, ReadOnlyMemory<byte> Body = default)
{
    public List<HttpField> Headers { get; } = [];

    /// <summary>Optional ordered metadata, sent only when the peer accepts trailers.</summary>
    public List<HttpField> Trailers { get; } = [];

    readonly ResponseBodyWriter? writer;
    readonly string? text;
    readonly int? generatedLength;

    private HttpResponse(int status, int length, ResponseBodyWriter? writer, string? text) : this(status)
    {
        generatedLength = length;
        this.writer = writer;
        this.text = text;
    }

    /// <summary>The representation length in bytes, including for HEAD.</summary>
    public int ContentLength => generatedLength ?? Body.Length;

    /// <summary>Write directly into the final wire buffer. HEAD skips the callback.</summary>
    public static HttpResponse Write(int contentLength, ResponseBodyWriter writer, int statusCode = 200)
    {
        ArgumentNullException.ThrowIfNull(writer);
        ArgumentOutOfRangeException.ThrowIfNegative(contentLength);
        return new(statusCode, contentLength, writer, null);
    }

    public static HttpResponse Text(string text, int statusCode = 200) =>
        new(statusCode, Encoding.UTF8.GetByteCount(text), null, text)
        {
            Headers = { new("Content-Type", "text/plain; charset=utf-8") }
        };

    internal bool GeneratesBody => generatedLength.HasValue;

    internal int Fill(Span<byte> destination)
    {
        if (text != null) return Encoding.UTF8.GetBytes(text, destination);
        // The span comes from a shared pool. Even a callback that reports a
        // full count without initializing every byte must not expose old data.
        destination.Clear();
        return writer!(destination);
    }
}
