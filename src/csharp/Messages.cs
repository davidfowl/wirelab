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

public sealed record HttpResponse(int StatusCode, ReadOnlyMemory<byte> Body = default)
{
    public List<HttpField> Headers { get; } = [];

    /// <summary>Optional ordered metadata, sent only when the peer accepts trailers.</summary>
    public List<HttpField> Trailers { get; } = [];

    public static HttpResponse Text(string text, int statusCode = 200) =>
        new(statusCode, Encoding.UTF8.GetBytes(text))
        {
            Headers = { new("Content-Type", "text/plain; charset=utf-8") }
        };
}
