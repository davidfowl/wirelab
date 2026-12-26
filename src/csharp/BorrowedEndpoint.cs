using System;

namespace Http11;

/// <summary>One named initial field. Count field lines, including empty ones,
/// without interpreting commas or applying the field's value grammar.</summary>
public sealed class EndpointField
{
    internal HeaderProjection Projection { get; }
    readonly int minimum, maximum;

    EndpointField(HeaderProjection projection, int minimum, int maximum) =>
        (Projection, this.minimum, this.maximum) = (projection, minimum, maximum);

    public static EndpointField None { get; } = new(HeaderProjection.None, 0, 0);
    public static EndpointField Required(string name) => new(HeaderProjection.Select(name), 1, 1);
    public static EndpointField Optional(string name) => new(HeaderProjection.Select(name), 0, 1);
    public static EndpointField Many(string name) => new(HeaderProjection.Select(name), 0, Limits.Fields);

    internal bool Accepts(int count) => count >= minimum && count <= maximum;
}

/// <summary>The handler runs synchronously after all content and trailers have been checked.</summary>
public delegate BorrowedReply BorrowedRequestHandler(BorrowedRequest request);

/// <summary>Valid only for the call. Copy any bytes needed later. Initial
/// fields are limited to the declared name, trailers are separate and complete.</summary>
public readonly ref struct BorrowedRequest
{
    readonly ReadOnlyMemory<byte> body;
    public string Method { get; }
    public string Path { get; }
    public string Target { get; }
    public string Authority { get; }
    public ReadOnlySpan<HttpField> SelectedHeaders { get; }
    public ReadOnlySpan<HttpField> Trailers { get; }
    public ReadOnlySpan<byte> Body => body.Span;

    internal BorrowedRequest(in RequestHead head, HttpField[] headers, ReadOnlyMemory<byte> body, HttpField[] trailers)
    {
        Method = head.Method;
        Path = head.Path;
        Target = head.Target;
        Authority = head.Authority;
        SelectedHeaders = headers;
        this.body = body;
        Trailers = trailers;
    }

    /// <summary>Null for a missing field, empty string for an empty field.
    /// Throws on repeated lines. Use SelectedHeaders to read all lines in order.</summary>
    public string? SingleValue => SelectedHeaders.Length switch
    {
        0 => null,
        1 => SelectedHeaders[0].Value,
        _ => throw new InvalidOperationException("Expected at most one field line.")
    };

    /// <summary>Return the raw query without its leading question mark or
    /// percent decoding. A trailing question mark yields true and an empty span.</summary>
    public bool TryGetRawQuery(out ReadOnlySpan<char> query)
    {
        int start = Target.IndexOf('?');
        query = start < 0 ? default : Target.AsSpan(start + 1);
        return start >= 0;
    }

    /// <summary>Return the decoded body under the existing write lease.</summary>
    public BorrowedReply Echo(HttpField? header = null)
    {
        var response = new HttpResponse(200, body);
        if (header is HttpField value) response.Headers.Add(value);
        return response;
    }
}

/// <summary>The server's echo can refer to rented input until the write completes.
/// It cannot be retained by the application or converted back to an owned response.</summary>
public readonly ref struct BorrowedReply
{
    internal HttpResponse Response { get; }
    private BorrowedReply(HttpResponse response) => Response = response;
    public static implicit operator BorrowedReply(HttpResponse response) => new(response);
}
