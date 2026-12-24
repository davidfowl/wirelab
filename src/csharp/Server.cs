using System;
using System.Buffers;
using Http11;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

sealed partial class Wire
{
    static readonly TimeSpan FixtureHandoffTimeout = TimeSpan.FromSeconds(5);
    public static Task Listen() => Listen(new ServerOptions { Port = 18094, MaxConnections = 4 }, null, default);

    internal static async Task Listen(ServerOptions settings, RequestHandler? handler, CancellationToken stop)
    {
        using var listener = new TcpListener(settings.Address, settings.Port);
        listener.Start(settings.Backlog);
        // RFC 9112 §9.3.2 orders one connection. Each slot awaits its own
        // socket so a slow peer holds no lock or thread while waiting for I/O.
        async Task ConnectionSlot()
        {
            while (true)
            {
                TcpClient accepted;
                try { accepted = await listener.AcceptTcpClientAsync(stop); }
                catch (SocketException) when (!stop.IsCancellationRequested)
                {
                    await Task.Delay(TimeSpan.FromMilliseconds(100), stop);
                    continue;
                }
                using var socket = accepted;
                try
                {
                    socket.NoDelay = true;
                    await RunAsync(socket.GetStream(), settings, handler, stop);
                    // RFC 9112 section 9.6. Never parse late bytes as another request.
                    socket.Client.Shutdown(SocketShutdown.Send);
                    using var closing = new CancellationTokenSource(settings.DrainTimeout);
                    byte[] discard = ArrayPool<byte>.Shared.Rent(Limits.LineBytes);
                    try
                    {
                        var window = discard.AsMemory(0, Limits.LineBytes);
                        for (int i = 0; i < Limits.DrainReads; i++)
                        {
                            closing.Token.ThrowIfCancellationRequested();
                            if (await socket.Client.ReceiveAsync(window, SocketFlags.None, closing.Token) == 0) break;
                        }
                    }
                    finally { ArrayPool<byte>.Shared.Return(discard, clearArray: true); }
                }
                catch (Exception ex) when (ex is SocketException or IOException or OperationCanceledException) { }
            }
        }
        var slots = new Task[settings.MaxConnections];
        for (int i = 0; i < slots.Length; i++) slots[i] = ConnectionSlot();
        await Task.WhenAll(slots);
    }

    static bool Token(char c) => char.IsAsciiLetterOrDigit(c) || "!#$%&'*+-.^_`|~".Contains(c);
    static (string, string) Field(string s)
    {
        int k = s.IndexOf(':');
        if (k < 1) throw new InvalidDataException();
        for (int i = 0; i < k; i++) if (!Token(s[i])) throw new InvalidDataException();
        return (s[..k].ToLowerInvariant(), s.AsSpan(k + 1).Trim(" \t").ToString());
    }

    public sealed class Rejection(int status) : Exception
    {
        public int Status => status;
    }

    static int Count(string s, int radix)
    {
        if (s.Length == 0) throw new InvalidDataException();
        int n = 0;
        foreach (char c in s)
        {
            int d = char.IsAsciiDigit(c) ? c - '0' : c is >= 'a' and <= 'f' ? c - 'a' + 10 :
                c is >= 'A' and <= 'F' ? c - 'A' + 10 : 16;
            if (d >= radix) throw new InvalidDataException();
            if (n <= Limit) n = n * radix + d;
        }
        if (n > Limit) throw new Rejection(413);
        return n;
    }

    static int Chunk(string s)
    {
        int i = 0;
        while (i < s.Length && char.IsAsciiHexDigit(s[i])) i++;
        int n = Count(s[..i], 16);
        int state = 0;
        while (i < s.Length)
        {
            state = ExtensionTable.Step(state, ExtClassTable.Step(s[i++]));
            if (state == 9) throw new InvalidDataException();
        }
        if (ExtensionTable.Step(state, 8) != 0) throw new InvalidDataException();
        return n;
    }

    async Task<Trailer[]> Pump(Mode mode, int size, MemoryStream? stage, Stream? destination = null)
    {
        if (mode == Mode.Empty) return [];
        if (mode is not (Mode.Fixed or Mode.Chunks or Mode.Eof)) throw new InvalidDataException();
        int remaining = options.MaxBodyBytes, overhead = Limits.ChunkOverhead;
        while (true)
        {
            if (mode == Mode.Eof)
            {
                if (pos == end)
                {
                    pos = 0;
                    end = await transport.ReadAsync(ReadWindow, token);
                    if (end == 0) return [];
                }
                size = end - pos;
            }
            if (mode == Mode.Chunks)
            {
                string line = await Line();
                // RFC 9112 §7.1.1 recommends an aggregate extension limit. Many tiny
                // chunks can fit the body budget. Charge each size line and both CRLFs
                // separately, even for the last chunk (CVE-2024-22019, evidence/METADATA.md).
                overhead -= line.Length + 4;
                if (overhead < 0) throw new InvalidDataException();
                size = Chunk(line);
                // The zero chunk starts the trailer section (RFC 9112 §7.1). Require
                // its final blank line before reuse, even with no fields. CVE-2023-46589,
                // spec/TRAILERS.md. A trailer error ends this exchange.
                if (size == 0) return await ReadTrailers();
            }
            if (size > remaining) throw new Rejection(413);
            remaining -= size;
            while (size > 0)
            {
                await Fill();
                int n = Math.Min(size, end - pos);
                if (destination != null)
                {
                    await destination.WriteAsync(input.AsMemory(pos, n), token);
                    await destination.FlushAsync(token);
                }
                else if (stage != null) stage.Write(input, pos, n);
                else
                {
                    await Write($"{n:x}\r\n");
                    await transport.WriteAsync(input.AsMemory(pos, n), token);
                    await Write("\r\n");
                }
                pos += n;
                size -= n;
            }
            if (mode == Mode.Eof) continue;
            if (mode != Mode.Chunks) return [];
            // CVE-2025-43859 (evidence/LINES.md). Even if the payload ends in CRLF,
            // RFC 9112 §7.1 requires another CRLF exactly here. Accept zero line bytes.
            await ReadLine(0);
        }
    }

    static string Start(int status, bool close) =>
        $"HTTP/1.1 {status} {(status == 200 ? "OK" : "")}\r\nDate: {DateTime.UtcNow:R}\r\n" +
        (close ? "Connection: close\r\n" : "");

    async ValueTask<string> RequestLine(bool first)
    {
        // Only EOF before the first byte of a new request is an idle close.
        // Fill leaves buffered bytes untouched, including a pipelined successor.
        if (first) await Fill();
        try
        {
            return await Line();
        }
        catch (EndOfStreamException ex)
        {
            throw new InvalidDataException("Incomplete request head", ex);
        }
    }

    async Task Session(CancellationTokenSource timeout)
    {
        uint used = 0;
        while (Quota.Admit(used))
        {
            bool committed = false;
            try
            {
                // RFC 9112 §9.5 leaves the duration to us. Start one deadline for the
                // whole head so each byte cannot restart the clock (CVE-2018-12122,
                // lean/PhaseClock.lean).
                timeout.CancelAfter(options.HeaderTimeout);
                string line = await RequestLine(true);
                string[] parts = line.Split(' ');
                if (parts.Length != 3 || parts[0].Length == 0) throw new InvalidDataException();
                foreach (char c in parts[0]) if (!Token(c)) throw new InvalidDataException();
                foreach (char c in parts[1]) if (c < '!' || c > '~' || c == '#') throw new InvalidDataException();
                if (parts[1].Length == 0) throw new InvalidDataException();
                int versionError = VersionError(parts[2]);
                if (versionError == 505)
                {
                    committed = true;
                    await Write(Start(505, true) + "Content-Type: text/plain\r\nContent-Length: 18\r\n\r\n" +
                        (parts[0] == "HEAD" ? "" : "HTTP/1.1 required\n"));
                    return;
                }
                if (versionError != 0) throw new Rejection(versionError);
                var (path, absolute) = Target(parts[0], parts[1]);
                bool connect = parts[0] == "CONNECT";
                var negotiation = new Negotiation();
                string? host = null;
                bool close = !Quota.AllowReuse(used) || used + 1 >= options.MaxRequests;
                Tags required = default, excluded = default;
                Ranges ranges = default;
                DateField ius = default, ims = default;
                var expectations = new Expectations();
                used = Quota.Debit(used);
                List<HttpField>? headers = application == null ? null : [];
                int length = -1, budget = Limits.SectionBytes - line.Length - 2;
                var chain = new TransferChain();
                var preferences = new TransferChain();
                for (int count = 0; ; count++)
                {
                    var raw = await RequestLine(false);
                    budget -= raw.Length + 2;
                    if (budget < 0) throw new Rejection(431);
                    if (raw == "") break;
                    if (count >= Limits.Fields) throw new Rejection(431);
                    var (name, value) = Field(raw);
                    headers?.Add(new(name, value));
                    switch (name)
                    {
                        case "range": ranges.Push(value); break;
                        case "if-range": ranges.IfRange(value); break;
                        case "if-unmodified-since": ius.Push(value); break;
                        case "if-modified-since": ims.Push(value); break;
                        case "if-match": required.Push(value, true); break;
                        case "if-none-match": excluded.Push(value, false); break;
                        case "host":
                            if (host != null || !Host(value)) throw new InvalidDataException();
                            host = value;
                            break;
                        case "expect":
                            expectations.Push(value);
                            break;
                        case "te":
                            preferences.Push(value, preferences: true);
                            break;
                        case "upgrade": negotiation.Upgrade(value); break;
                        case "connection": negotiation.Connection(value); break;
                        case "content-length":
                            foreach (string item in value.Split(','))
                            {
                                int n = Count(item.Trim(' ', '\t'), 10);
                                if (length >= 0 && n != length) throw new InvalidDataException();
                                length = n;
                            }
                            break;
                        // CVE-2024-1135 (evidence/CODINGS.md). A later field can change which
                        // coding is final. Keep one ordered chain across lines (RFC 9110 §5.3),
                        // then decide framing before decoder support (RFC 9112 §§6.1, 6.3).
                        case "transfer-encoding":
                            chain.Push(value);
                            break;
                    }
                }
                close |= negotiation.Closing;
                var coding = chain.Finish();
                var mode = Policy.Select(Role.Request, coding, length < 0 ? Length.Absent : Length.Valid);
                if (host == null) throw new InvalidDataException();
                int error = Capability.Lookup((int)mode, chain.Unsupported ? 1 : 0);
                if (error != 0) throw new Rejection(error);
                if (expectations.Refused) throw new Rejection(417);
                if (application != null && connect) throw new Rejection(501);
                if (length > options.MaxBodyBytes) throw new Rejection(413);
                if (connect && parts[1] != "localhost:18094") throw new Rejection(403);
                bool expect = expectations.Pending;
                if (application == null && (connect || (parts[0] == "GET" && path == "/handoff")))
                {
                    if (close || expect || length > 0 || coding != Transfer.Absent ||
                        (connect ? host != "localhost:18094" : !negotiation.Nominated || !negotiation.Offered))
                        throw new InvalidDataException();
                    timeout.CancelAfter(FixtureHandoffTimeout);
                    committed = true;
                    await Write(connect ? Start(200, false) + "\r\n" :
                        "HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: fixture/1\r\n\r\n");
                    await Opaque(transport);
                    return;
                }
                int resource = application == null ? Resource(path) : 0;
                int routing = application != null || path == "*" ? 0 : MethodTable.Step(resource, Verb(parts[0]));
                bool tagged = application == null && path is "/health" or "/status/304";
                if (routing == 0 && resource is 1 or 2)
                    routing = Condition(required, excluded, tagged || path == "/authority", tagged, resource == 2, ius.Stamp, ims.Stamp);
                int selected = routing == 0 && tagged && parts[0] == "GET" ? ranges.Select(3) : 200;
                if (selected == 416) routing = 416;
                if (routing is 304 or >= 400 && expect && (mode == Mode.Chunks || length > 0))
                {
                    committed = true;
                    await MethodReply(routing, resource, true, tagged);
                    return;
                }
                timeout.CancelAfter(options.BodyTimeout);
                if (expect && (mode == Mode.Chunks || length > 0)) await Write("HTTP/1.1 100 Continue\r\n\r\n");
                bool live = application == null && routing == 0 && parts[0] == "POST" && path == "/stream";
                bool retain = application != null || routing == 0 && parts[0] == "POST" && path is "/echo" or "/trailers";
                using var stage = retain ? new MemoryStream() : null;
                if (live)
                {
                    committed = true;
                    await Write(Start(200, close) + "Transfer-Encoding: chunked\r\n\r\n");
                }
                Trailer[] trailers;
                try
                {
                    // RFC 9112 §9.3 requires reading the whole request or closing. Even an
                    // application that ignores the body must never inherit a partial read
                    // as the next request (CVE-2022-22720, evidence/DRAIN.md).
                    trailers = await Pump(mode, Math.Max(0, length), stage, live || retain ? null : Stream.Null);
                }
                catch (EndOfStreamException ex) when (!committed)
                {
                    // Only a framed request body is outstanding here. Idle EOF
                    // and EOF after response commitment must stay silent.
                    throw new InvalidDataException("Incomplete request body", ex);
                }
                if (application != null)
                {
                    var request = new HttpRequest(parts[0], parts[1], path, SelectAuthority(absolute, host),
                        headers!, stage!.GetBuffer().AsMemory(0, (int)stage.Length),
                        Array.ConvertAll(trailers, t => new HttpField(t.Name, t.Value)));
                    committed = true;
                    if (!await DispatchAsync(request, close, negotiation.Te, preferences.Willing, timeout)) return;
                }
                else if (routing != 0)
                {
                    committed = true;
                    await MethodReply(routing, resource, close, tagged);
                }
                else if (live) await Write("0\r\n\r\n");
                else if (parts[0] == "POST" && path == "/trailers")
                {
                    committed = true;
                    await TraceReply(stage!, trailers, negotiation.Te && preferences.Willing && !negotiation.LocalTrace, close);
                }
                else
                {
                    int status = 200;
                    ReadOnlyMemory<byte> data = default;
                    switch ((parts[0], path))
                    {
                        case ("OPTIONS", "*"): status = 204; break;
                        case ("GET" or "HEAD", "/health" or "/status/304"): data = "ok\n"u8.ToArray(); break;
                        case ("GET" or "HEAD", "/authority"): data = System.Text.Encoding.ASCII.GetBytes(SelectAuthority(absolute, host)); break;
                        case ("GET" or "HEAD", "/status/204"): status = 204; break;
                        case ("GET" or "HEAD", "/status/205"): status = 205; break;
                        case ("POST", "/echo"): data = stage!.GetBuffer().AsMemory(0, (int)stage.Length); break;
                        default: status = 404; break;
                    }
                    string extra = tagged ? Validator + AcceptBytes + LastModified : "";
                    if (selected == 206)
                    {
                        status = 206;
                        extra = Validator + AcceptBytes + (ranges.Guard is null ? LastModified : "") +
                            $"Content-Range: bytes {ranges.Begin}-{ranges.End - 1}/{data.Length}\r\n";
                        data = data[ranges.Begin..ranges.End];
                    }
                    string framing = status is 204 or 304 ? "" : $"Content-Length: {data.Length}\r\n";
                    committed = true;
                    if (path == "*") framing = "Allow: GET, HEAD, POST, OPTIONS\r\n";
                    await Write(Start(status, close) + extra + framing + "\r\n");
                    if (parts[0] != "HEAD") await transport.WriteAsync(data, token);
                }
                if (close) return;
            }
            catch (Exception ex) when (ex is InvalidDataException or Rejection)
            {
                if (!committed) await Write(Start(ex is Rejection r ? r.Status : 400, true) + "Content-Length: 0\r\n\r\n");
                return;
            }
        }
    }
}
