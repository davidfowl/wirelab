using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

// Compiled into a disposable copy of Http11 to call the actual private methods.
sealed partial class Wire
{
    static void Main(string[] args)
    {
        string[] cases = ["search", "length", "try", "line", "repeat", "refill", "split", "crlf"];
        int round = int.Parse(args[0]);
        foreach (int length in new[] { 12, 4096 })
        for (int i = 0; i < cases.Length; i++)
        {
            int index = (round + i) % cases.Length;
            string mode = cases[index];
            byte[] bytes = Encoding.ASCII.GetBytes("X: " + new string('x', length - 3) + "\r\nY: next\r\n");
            int cut = mode switch { "split" => length / 2, "crlf" => length + 1, _ => bytes.Length };
            using var stream = new Feed(bytes, cut);
            using var wire = new Wire(stream, default);
            wire.Sample(mode, stream, bytes, length, (length == 12 ? 2097152 : 262144) / (index >= 5 ? 4 : 1));
        }
    }

    void Sample(string mode, Feed stream, byte[] bytes, int length, int count)
    {
        const int cap = Http11.Limits.LineBytes;
        bytes.CopyTo(input, 0);
        end = bytes.Length;
        var expected = input.AsMemory(0, length);
        var suffix = bytes.AsMemory(length + 2);
        void Batch(int n)
        {
            switch (mode)
            {
                case "search":
                    for (int i = 0; i < n; i++)
                        if (input.AsSpan(0, end).IndexOfAny(LineStops) != length) throw new InvalidDataException();
                    break;
                case "length":
                    for (int i = 0; i < n; i++)
                        if (BufferedLength(input.AsSpan(0, end), cap, out int stop) != length || stop != length)
                            throw new InvalidDataException();
                    break;
                case "try":
                    for (int i = 0; i < n; i++)
                    {
                        pos = 0;
                        if (!TryBufferedLine(cap, out _, out var line) || !line.Equals(expected) || pos != length + 2)
                            throw new InvalidDataException();
                    }
                    break;
                case "line":
                case "repeat":
                    for (int i = 0; i < n; i++)
                    {
                        pos = 0;
                        var read = ReadLineBytes(cap);
                        if (!read.IsCompletedSuccessfully || !read.Result.Equals(expected) || pos != length + 2)
                            throw new InvalidDataException();
                    }
                    break;
                default:
                    int start = stream.Reads;
                    for (int i = 0; i < n; i++)
                    {
                        pos = end = 0;
                        var read = ReadLineBytes(cap);
                        if (!read.IsCompletedSuccessfully || !read.Result.Span.SequenceEqual(bytes.AsSpan(0, length)) ||
                            !input.AsSpan(pos, end - pos).SequenceEqual(suffix.Span)) throw new InvalidDataException();
                    }
                    if (stream.Reads - start != n * (mode == "refill" ? 1 : 2)) throw new InvalidDataException();
                    break;
            }
        }

        Batch(count / 8);
        Console.WriteLine("ready");
        if (Console.ReadLine() == null) throw new EndOfStreamException();
        long before = GC.GetAllocatedBytesForCurrentThread();
        long time = Stopwatch.GetTimestamp();
        Batch(count);
        double elapsed = Stopwatch.GetElapsedTime(time).TotalNanoseconds;
        long allocated = GC.GetAllocatedBytesForCurrentThread() - before;
        Console.WriteLine("done");
        if (Console.ReadLine() == null) throw new EndOfStreamException();
        if ((splitLine != null) != (mode is "split" or "crlf")) throw new InvalidDataException();
        Console.WriteLine($"{length},{mode},{count},{allocated},{elapsed:F0},{input.Length},{splitLine?.Length ?? 0}");
    }

    sealed class Feed(byte[] bytes, int cut) : MemoryStream
    {
        int offset;
        public int Reads { get; private set; }

        public override ValueTask<int> ReadAsync(Memory<byte> destination, CancellationToken cancellation = default)
        {
            int n = (offset == 0 ? cut : bytes.Length) - offset;
            bytes.AsSpan(offset, n).CopyTo(destination.Span);
            offset = offset + n == bytes.Length ? 0 : cut;
            Reads++;
            return new(n);
        }
    }
}
