using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using Http11;

sealed partial class Wire
{
    enum Case { Number, Start, Get, GetRent, Echo3, Echo4096, Fit, Grow }

    // Same call order as DispatchAsync for content without chunks or trailers.
    void Content(HttpResponse response)
    {
        var plan = PlanResponse(response.StatusCode, response.ContentLength.GetValueOrDefault(), false);
        SerializeEnvelope(response, false, plan, false, false);
        if (SelectWrite(plan, false, response.Body.Length, output.Free) == BodyWrite.Combined)
            output.Append(response.Body.Span);
    }

    int Run(Case test, HttpResponse response, byte[] block, int iterations)
    {
        int total = 0;
        for (int i = 0; i < iterations; i++)
        {
            switch (test)
            {
                case Case.Number: output.Number(response.StatusCode); break;
                case Case.Start: output.Start(response.StatusCode, false); break;
                case Case.Fit:
                case Case.Grow:
                    output.Append(block);
                    output.Append(block.AsSpan(0, test == Case.Grow ? 1 : 0));
                    break;
                default: Content(response); break;
            }
            total += output.Count;
            if (test == Case.GetRent) output.Dispose();
            else output.Reset();
        }
        return total;
    }

    int Check(Case test, HttpResponse response, byte[] block)
    {
        if (test == Case.Number) output.Number(response.StatusCode);
        else if (test == Case.Start) output.Start(response.StatusCode, false);
        else if (test is Case.Fit or Case.Grow)
        {
            output.Append(block);
            output.Append(block.AsSpan(0, test == Case.Grow ? 1 : 0));
        }
        else Content(response);
        string actual = Encoding.ASCII.GetString(output.Written.Span);
        string expected;
        if (test == Case.Number) expected = "200";
        else if (test is Case.Fit or Case.Grow) expected = new string('x', block.Length + (test == Case.Grow ? 1 : 0));
        else
        {
            const string start = "HTTP/1.1 200 OK\r\nDate: ";
            string date = actual.Substring(start.Length, 29);
            _ = DateTime.ParseExact(date, "R", CultureInfo.InvariantCulture);
            expected = start + date + "\r\n";
            if (test is Case.Get or Case.GetRent) expected += "Content-Type: text/plain; charset=utf-8\r\n";
            if (test != Case.Start)
                expected += $"Content-Length: {response.Body.Length}\r\n\r\n" + Encoding.ASCII.GetString(response.Body.Span);
        }
        if (actual != expected) throw new InvalidDataException(test.ToString());
        int capacity = output.Count + output.Free;
        output.Reset();
        if (output.Count != 0 || output.Free != (capacity > Limits.LineBytes ? 0 : capacity))
            throw new InvalidDataException("Reset");
        return actual.Length;
    }

    static void Main(string[] args)
    {
        using var wire = new Wire(Stream.Null, default);
        using var process = Process.GetCurrentProcess();
        byte[] block = Encoding.ASCII.GetBytes(new string('x', 8192));
        var get = new HttpResponse(200, "Hello World!"u8.ToArray())
        {
            Headers = { new("Content-Type", "text/plain; charset=utf-8") }
        };
        var echo3 = new HttpResponse(200, "abc"u8.ToArray());
        var echo4096 = new HttpResponse(200, block.AsMemory(0, 4096));
        var cases = Enum.GetValues<Case>();
        if (args[0] == "reverse") Array.Reverse(cases);
        foreach (var test in cases)
        {
            var response = test switch { Case.Echo3 => echo3, Case.Echo4096 => echo4096, _ => get };
            int size = wire.Check(test, response, block);
            int count = test switch
            {
                Case.Number => 4_000_000, Case.Fit or Case.Grow => 100_000,
                Case.Start => 800_000, _ => 400_000
            };
            if (wire.Run(test, response, block, 8192) != 8192 * size) throw new InvalidDataException();
            long cpu = process.TotalProcessorTime.Ticks;
            long bytes = GC.GetAllocatedBytesForCurrentThread();
            long start = Stopwatch.GetTimestamp();
            int total = wire.Run(test, response, block, count);
            long wall = Stopwatch.GetElapsedTime(start).Ticks;
            bytes = GC.GetAllocatedBytesForCurrentThread() - bytes;
            cpu = process.TotalProcessorTime.Ticks - cpu;
            if (total != size * count) throw new InvalidDataException();
            Console.WriteLine($"{test},{count},{size},{wall},{cpu},{bytes}");
        }
    }
}
