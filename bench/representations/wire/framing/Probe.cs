using System;
using System.Buffers;
using System.Buffers.Text;
using System.Diagnostics;
using System.IO;
using System.Runtime.CompilerServices;
using System.Text;

// Included only in a disposable build of the actual Http11 project.
sealed partial class Wire
{
    // The driver inserts PayloadAvailable's servingRequest block here.
    static int RequestChunk(ReadOnlyMemory<byte> line)
    {
        // CHECK_REQUEST_HEX
        return Chunk(line.Span);
    }

    static readonly SearchValues<byte> Hex = SearchValues.Create("0123456789abcdefABCDEF"u8);

    static int SearchChunk(ReadOnlyMemory<byte> line)
    {
        if (line.Span.ContainsAnyExcept(Hex)) throw new InvalidDataException();
        return Chunk(line.Span);
    }

    static int OnceChunk(ReadOnlyMemory<byte> line)
    {
        var s = line.Span;
        if (!Utf8Parser.TryParse(s, out uint n, out int used, 'X'))
        {
            // On overflow, check the whole spelling before assigning 413.
            if (s.IsEmpty || s.ContainsAnyExcept(Hex)) throw new InvalidDataException();
            throw new Rejection(413);
        }
        if (used != s.Length) throw new InvalidDataException();
        if (n > Limit) throw new Rejection(413);
        return (int)n;
    }

    // ROOT_VARIANT

    static int OriginalLine(ReadOnlyMemory<byte> line)
    {
        var (method, target, error) = ParseRequestLine(line.Span);
        return method.Length + target.Length + error;
    }

    static int LiteralLine(ReadOnlyMemory<byte> line)
    {
        var (method, target, error) = RootLine(line.Span);
        return method.Length + target.Length + error;
    }

    delegate int Read(ReadOnlyMemory<byte> line);

    static void Validate(Read read)
    {
        void Check(string line, int expected)
        {
            int result;
            try { result = read(Encoding.Latin1.GetBytes(line)); }
            catch (InvalidDataException) { result = -400; }
            catch (Rejection e) when (e.Status == 413) { result = -413; }
            if (result != expected) throw new InvalidOperationException("Chunk outcome");
        }
        // Cases from tests/library/csharp/ChunkLineChecks.cs.
        foreach (string s in new[] { "", " 1", "+1", "1 ", "1\t", "1;", "1;a", "1;a=b", "1 ;a",
                                     "0x1", "1g", "1;k=", "1;k=\"open", "1;\u00ff" })
            Check(s, -400);
        foreach (string s in new[] { "1000001", "ffffffff", "100000000", new string('F', 8192) })
            Check(s, -413);
        Check("1000000", Limit);
        Check("000a", 10);
        Check("000A", 10);
        Check(new string('0', 8191) + "6", 6);
        Check("00", 0);
    }

    static void Measure(string label, string text, int expected, int n, Read[] methods, bool check)
    {
        ReadOnlyMemory<byte> bytes = Encoding.ASCII.GetBytes(text);
        foreach (Read read in methods)
            for (int i = 0; i < 2048; i++)
                if (read(bytes) != expected) throw new InvalidDataException(label);
        if (check) return;
        using var process = Process.GetCurrentProcess();
        for (int round = 0; round < 12; round++)
        for (int order = 0; order < methods.Length; order++)
        {
            // Each position equally often, then reverse the rotation.
            int index = (round + order) % methods.Length;
            Read read = methods[round < 6 ? index : methods.Length - index - 1];
            long sum = 0;
            var cpu = process.TotalProcessorTime;
            long start = GC.GetAllocatedBytesForCurrentThread();
            for (int i = 0; i < n; i++) sum += read(bytes);
            long allocated = GC.GetAllocatedBytesForCurrentThread() - start;
            long ticks = (process.TotalProcessorTime - cpu).Ticks;
            if (sum != (long)n * expected || ticks <= 0) throw new InvalidOperationException(label);
            Console.WriteLine($"{label},{round},{order},{read.Method.Name},{n},{sum},{ticks},{allocated}");
        }
    }

    static void Main(string[] args)
    {
        bool check = args is ["check"];
        Read[] chunks = [RequestChunk, SearchChunk, OnceChunk];
        foreach (var read in chunks) Validate(read);
        Console.WriteLine("case,round,order,method,n,checksum,cpu_ticks,bytes");
        Measure("last", "0", 0, 262144, chunks, check);
        Measure("three", "3", 3, 262144, chunks, check);
        Measure("block", "1000", 4096, 262144, chunks, check);
        Measure("limit", "1000000", Limit, 262144, chunks, check);
        Measure("padded", new string('0', 8191) + "6", 6, 512, chunks, check);

        Read[] lines = [OriginalLine, LiteralLine];
        foreach (string path in new[] { "/", "/echo", "/abc?q=1", "/" + new string('x', 1024) })
        {
            var input = Encoding.ASCII.GetBytes($"GET {path} HTTP/1.1");
            var result = ParseRequestLine(input);
            if (result != ("GET", path, 0) || RootLine(input) != result) throw new InvalidDataException();
        }
        Measure("root", "GET / HTTP/1.1", 4, 131072, lines, check);
        Measure("echo", "POST /echo HTTP/1.1", 9, 131072, lines, check);
        Measure("query", "GET /abc?q=1 HTTP/1.1", 11, 131072, lines, check);
    }
}
