using System.Buffers.Text;
using System.Diagnostics;
using System.Text;
using Http11;

if (args is ["--chunk-lines"])
{
    ChunkLineProbe.Run();
    return;
}

if (args is ["--upload-reads"])
{
    UploadReadProbe.Run();
    return;
}

if (args is ["--suspended-reads"])
{
    SuspendedReadProbe.Run();
    return;
}

if (args is ["--forward", var engine, var peerPort, var warmup, var requests])
{
    await ForwardProbe.Run(engine, int.Parse(peerPort), int.Parse(warmup), int.Parse(requests));
    return;
}

if (args is ["--request-bodies"])
{
    RequestProbe.Run();
    return;
}

if (args is ["--uploads", var port])
{
    await PoolProbe.Run(int.Parse(port));
    return;
}

if (args is ["--sources"])
{
    await SourceProbe.Run();
    return;
}

if (args is ["--downloads"])
{
    await DownloadProbe.Run();
    return;
}

if (args is ["--bodies"])
{
    BodyProbe.Run();
    return;
}

// Exercise the public connection API. All reads, handler calls and writes
// complete inline, so thread-local allocation counters span the whole run.
const int batch = 64;
var options = new ServerOptions { MaxRequests = batch };
bool scans = args is ["--scans", _];
int rounds = scans ? int.Parse(args[1]) : args.Length == 0 ? 128 : int.Parse(args.Single());
ArgumentOutOfRangeException.ThrowIfNegativeOrZero(rounds);
using var process = Process.GetCurrentProcess();
Console.WriteLine("workload,requests,read_bytes,write_bytes,receive_alloc,handler_alloc,send_alloc,other_alloc,total_alloc,cpu_ticks,wall_ticks,writes");
const string path = "/control/links";
const string label = "  red:blue  ";
var workloads = new List<(string Name, int Fields, int Width, int Fragment, string Target, string Key, string Label)>
{
    ("links", 0, 0, 8192, path, "X-Pad", label),
    ("wide", 1, 4096, 8192, path, "X-Pad", label),
    ("many", 50, 8, 8192, path, "X-Pad", label),
    ("split", 0, 0, 1, path, "X-Pad", label)
};
if (scans)
{
    workloads.Add(("long-name", 1, 8, 8192, path, new string('X', 4096), label));
    workloads.Add(("long-target", 0, 0, 8192, "/" + new string('a', 4095), "X-Pad", label));
    workloads.Add(("escaped", 0, 0, 8192, "/" + string.Concat(Enumerable.Repeat("item%20", 128)), "X-Pad", label));
    workloads.Add(("absolute", 0, 0, 8192, "http://example.org/control/links?q=yes", "X-Pad", label));
    workloads.Add(("long-reply", 0, 0, 8192, path, "X-Pad", new string('v', 4096)));
}
foreach (var (name, fields, width, fragment, target, key, reply) in workloads)
{
    using var stream = new Exchange(fields, width, fragment, batch, target, key, reply);
    RequestHandler handler = stream.Handle;
    void Run(int connections)
    {
        for (int i = 0; i < connections; i++)
        {
            stream.Begin();
            Task task = HttpServer.ServeConnectionAsync(stream, options, handler);
            if (!task.IsCompleted) throw new InvalidOperationException("Measurement crossed an async boundary");
            task.GetAwaiter().GetResult();
            stream.Check();
        }
    }

    Run(32);
    stream.ResetCounters();
    var cpu = process.TotalProcessorTime;
    long start = Stopwatch.GetTimestamp();
    long before = GC.GetAllocatedBytesForCurrentThread();
    Run(rounds);
    long total = GC.GetAllocatedBytesForCurrentThread() - before;
    var elapsed = Stopwatch.GetElapsedTime(start);
    cpu = process.TotalProcessorTime - cpu;
    long other = total - stream.Receive - stream.Handler - stream.Send;
    if (other < 0) throw new InvalidOperationException("Overlapping measurement windows");
    Console.WriteLine($"{name},{batch * rounds},{stream.ReadBytes},{stream.WrittenBytes},{stream.Receive},{stream.Handler},{stream.Send},{other},{total},{cpu.Ticks},{elapsed.Ticks},{stream.Writes}");
}

sealed class Exchange(int fields, int width, int fragment, int batch, string target, string key, string label) : ProbeStream
{
    readonly string value = new('a', width);
    readonly string normalized = key.ToLowerInvariant();
    readonly string expectedPath = target.StartsWith('/') ? target : "/control/links";
    readonly byte[] request = Encoding.ASCII.GetBytes($"GET {target} HTTP/1.1\r\nHost: example.org\r\n" +
        string.Concat(Enumerable.Repeat($"{key}: {new string('a', width)}\r\n", fields)) + "\r\n");
    readonly byte[] fieldsOnWire = Encoding.ASCII.GetBytes($"\r\nX-Label: {label}\r\nLink: </a>; rel=first; title=\"a,b\"\r\nLink: </b>; rel=last; title=\"c:d\"\r\nContent-Length: 3\r\n\r\n");
    int completed, offset;
    bool body;
    long mark;
    public long ReadBytes, WrittenBytes, Writes, Receive, Handler, Send;

    static long Allocated => GC.GetAllocatedBytesForCurrentThread();
    public void Begin() => completed = 0;
    public void ResetCounters() => ReadBytes = WrittenBytes = Writes = Receive = Handler = Send = 0;
    public void Check()
    {
        if (offset != 0 || body || completed != batch) throw new InvalidDataException("Incomplete exchange");
    }

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        if (completed == batch || body) throw new InvalidDataException("Unexpected read");
        if (offset == 0) mark = Allocated;
        int n = Math.Min(Math.Min(fragment, buffer.Length), request.Length - offset);
        request.AsSpan(offset, n).CopyTo(buffer.Span);
        offset += n;
        ReadBytes += n;
        return new(n);
    }

    public ValueTask<HttpResponse> Handle(HttpRequest message, CancellationToken token)
    {
        long entered = Allocated;
        Receive += entered - mark;
        if (offset != request.Length || message.Method != "GET" || message.Target != target || message.Path != expectedPath ||
            message.Authority != "example.org" || message.Headers.Count != fields + 1 ||
            !message.Body.IsEmpty || message.Trailers.Count != 0) throw new InvalidDataException("Request");
        for (int i = 1; i <= fields; i++)
            if (message.Headers[i] != new HttpField(normalized, value)) throw new InvalidDataException("Padding");
        var response = new HttpResponse(200, "abc"u8.ToArray());
        response.Headers.Add(new("X-Label", label));
        response.Headers.Add(new("Link", "</a>; rel=first; title=\"a,b\""));
        response.Headers.Add(new("Link", "</b>; rel=last; title=\"c:d\""));
        mark = Allocated;
        Handler += mark - entered;
        return new(response);
    }

    public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        Writes++;
        WrittenBytes += buffer.Length;
        var bytes = buffer.Span;
        if (!body)
        {
            bytes = ResponseFields(bytes, completed + 1 == batch);

            if (!bytes.StartsWith(fieldsOnWire))
                throw new InvalidDataException("Response fields");
            bytes = bytes[fieldsOnWire.Length..];
            if (bytes.IsEmpty)
            {
                body = true;
                return ValueTask.CompletedTask;
            }
        }
        if (!bytes.SequenceEqual("abc"u8)) throw new InvalidDataException("Body");
        Send += Allocated - mark;
        offset = 0;
        completed++;
        body = false;
        return ValueTask.CompletedTask;
    }
}

abstract class ProbeStream : Stream
{
    protected static ReadOnlySpan<byte> ResponseFields(ReadOnlySpan<byte> bytes, bool last)
    {
        var prefix = "HTTP/1.1 200 OK\r\nDate: "u8;
        if (!bytes.StartsWith(prefix) ||
            !Utf8Parser.TryParse(bytes[prefix.Length..], out DateTimeOffset _, out int n, 'R') || n != 29)
            throw new InvalidDataException("Status or Date");
        bytes = bytes[(prefix.Length + n)..];
        if (last)
        {
            var close = "\r\nConnection: close"u8;
            if (!bytes.StartsWith(close)) throw new InvalidDataException("Missing close");
            bytes = bytes[close.Length..];
        }
        return bytes;
    }

    public override bool CanRead => true;
    public override bool CanWrite => true;
    public override bool CanSeek => false;
    public override long Length => throw new NotSupportedException();
    public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
    public override void Flush() { }
    public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
    public override void SetLength(long value) => throw new NotSupportedException();
    public override int Read(byte[] buffer, int offset, int count) => throw new NotSupportedException();
    public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();
}
