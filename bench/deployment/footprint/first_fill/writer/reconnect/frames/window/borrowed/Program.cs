using System.Buffers;
using System.Text;
using Http11;

bool compact = args.Single() switch { "stock" => false, "scratch" => true, _ => throw new ArgumentException() };
foreach (int delta in new[] { -1, 0, 1 })
    await Peer.Check(compact, delta);

sealed class Peer(byte[] wire, int cut, int size) : ProbeStream
{
    const string Field = "0123456789abcdefghijklmnopqrstuv";
    const string Next = "GET /next HTTP/1.1\r\nHost: a\r\n\r\n";
    readonly ArrayBufferWriter<byte> output = new();
    int offset, calls;
    ReadOnlyMemory<byte> offered;
    bool echoed, borrowed;

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        int n = Math.Min(buffer.Length, offset == 0 ? cut : wire.Length - offset);
        if (n == 0 || calls == 1 && !echoed) throw new InvalidDataException("Unexpected refill");
        wire.AsMemory(offset, n).CopyTo(buffer);
        // Second read starts at the last two field bytes, then CRLF CRLF.
        if (offset == cut && n >= size + 6) offered = buffer.Slice(6, size);
        offset += n;
        return new(n);
    }

    public override async ValueTask WriteAsync(ReadOnlyMemory<byte> data, CancellationToken token = default)
    {
        await Task.Yield();
        if (data.Length == size)
        {
            borrowed = offered.Equals(data);
            echoed = true;
        }
        output.Write(data.Span);
    }

    public static async Task Check(bool compact, int delta)
    {
        // Stock has 8192 free bytes at refill. Retaining the first 32
        // field bytes leaves 8160. The last byte decides whether to stage.
        int size = 8192 - 32 - 6 + delta;
        byte[] body = new byte[size];
        for (int i = 0; i < size; i++) body[i] = (byte)i;
        byte[] head = Encoding.ASCII.GetBytes($"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: {size}\r\nX:{Field}\r\n\r\n");
        using var peer = new Peer([.. head, .. body, .. Encoding.ASCII.GetBytes(Next)], head.Length - 6, size);
        var plan = new EndpointPlan(new() { MaxRequests = 2 }, [
            Endpoint.Borrowed("POST", "/", EndpointField.Required("X"), req =>
            {
                if (++peer.calls != 1 || req.SingleValue != Field || !req.Body.SequenceEqual(body))
                    throw new InvalidDataException("First request");
                return req.Echo();
            }),
            Endpoint.Borrowed("GET", "/next", EndpointField.None, req =>
            {
                if (++peer.calls != 2 || !peer.echoed || !req.Body.IsEmpty)
                    throw new InvalidDataException("Successor");
                return new HttpResponse(200);
            })
        ]);
        await plan.ServeConnectionAsync(peer);
        var data = ResponseFields(peer.output.WrittenSpan, false);
        byte[] length = Encoding.ASCII.GetBytes($"\r\nContent-Length: {size}\r\n\r\n");
        if (!data.StartsWith(length) || !data[length.Length..].StartsWith(body) ||
            !ResponseFields(data[(length.Length + size)..], true).SequenceEqual("\r\nContent-Length: 0\r\n\r\n"u8) ||
            peer.calls != 2 || peer.offset != head.Length + body.Length + Next.Length || peer.borrowed != (!compact || delta <= 0))
            throw new InvalidDataException($"Echo or ownership for {size}");
        Console.WriteLine($"size={size} borrowed={peer.borrowed} replies=2");

    }
}
