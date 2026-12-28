using Http11;

// Use only the public record API. No assumptions about field layout or sentinel values.
ReadOnlyMemory<byte> bytes = "abc"u8.ToArray();
Check("empty", new(200), 200, 0, memory: true);
Check("memory", new(200, bytes[1..]), 200, 2, memory: true);
Check("text", HttpResponse.Text("é🙂", 201), 201, 6,
    header: new("Content-Type", "text/plain; charset=utf-8"));
Check("stream", HttpResponse.Stream(Stream), 200, null);
Check("duplex", HttpResponse.Duplex((_, _, _) => default, 202), 202, null);
Check("hints", HttpResponse.EarlyHints("</a>", _ => new(new HttpResponse(204))),
    103, null, header: new("Link", "</a>"));
Check("upgrade", HttpResponse.AcceptUpgrade((_, _) => default), 101, null);
Check("tunnel", HttpResponse.AcceptTunnel((_, _) => default), 200, null);

foreach (int n in new[] { 0, 1, int.MaxValue - 1, int.MaxValue })
{
    Check($"write {n}", HttpResponse.Write(n, Fill, 201), 201, n);
    Check($"stream {n}", HttpResponse.Stream(Stream, n, 202), 202, n);
}
foreach (int n in new[] { -1, int.MinValue })
{
    Reject(() => HttpResponse.Write(n, Fill));
    Reject(() => HttpResponse.Stream(Stream, n));
}

var independent = new HttpResponse(200);
var keys = new HashSet<HttpResponse> { independent };
Require(independent != new HttpResponse(200), "independent lists");
var copy = independent with { };
Require(keys.Contains(copy), "hash before copy");
var lazy = new HttpResponse(200);
var readers = new HttpResponse[32];
Parallel.For(0, readers.Length, i => readers[i] = lazy with { });
Require(readers.All(r => ReferenceEquals(r.Headers, lazy.Headers) &&
    ReferenceEquals(r.Trailers, lazy.Trailers)), "concurrent first access");
Console.WriteLine("HttpResponse lengths, copies, list identity and equality passed");

void Check(string name, HttpResponse response, int status, int? length,
    bool memory = false, HttpField? header = null)
{
    // Copy before reading either list. A later mutation is visible on both records.
    var clone = response with { };
    var (code, body) = clone;
    Require(code == status && body.Equals(response.Body), name);
    Require(response.ContentLength == length && clone.ContentLength == length, name);
    Require(!ReferenceEquals(response, clone) && clone == response && response.Equals((object)clone), name);
    var set = new HashSet<HttpResponse> { response };
    Require(clone.Headers.Count == (header.HasValue ? 1 : 0) &&
        (!header.HasValue || clone.Headers[0] == header) && clone.Trailers.Count == 0, name);
    Require(ReferenceEquals(response.Headers, clone.Headers) &&
        ReferenceEquals(response.Trailers, clone.Trailers) &&
        !ReferenceEquals(response.Headers, response.Trailers), name);
    clone.Headers.Add(new("X-Test", "a"));
    response.Trailers.Add(new("X-End", "b"));
    Require(response.Headers[^1].Value == "a" && clone.Trailers[^1].Value == "b" && set.Contains(clone), name);

    // Only memory-backed records derive their length from a replacement Body.
    var changed = clone with { Body = bytes };
    Require(changed.ContentLength == (memory ? bytes.Length : length) && !set.Contains(changed), name);
    Require((changed with { Body = body }) == response && (clone with { StatusCode = 404 }) != response, name);
}

static void Reject(Func<HttpResponse> create)
{
    try { create(); }
    catch (ArgumentOutOfRangeException e) when (e.ParamName == "contentLength") { return; }
    throw new InvalidOperationException("accepted a negative length");
}

static int Fill(Span<byte> _) => throw new InvalidOperationException("eager fill");
static ValueTask Stream(HttpResponseBody _, CancellationToken token) =>
    throw new InvalidOperationException("eager stream");

static void Require(bool condition, string name)
{
    if (condition) return;
    Console.Error.WriteLine($"Failed response contract: {name}");
    Environment.Exit(1);
}
