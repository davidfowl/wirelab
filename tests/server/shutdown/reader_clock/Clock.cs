// Temporary test assembly only. One staggered shutdown per process.
using System;
using System.Diagnostics;
using System.IO;
using System.Text.Json;
using System.Threading;

public sealed class ReaderClock : TimeProvider
{
    internal static readonly ReaderClock Grace = new();
    static readonly ReaderClock[] readers = new ReaderClock[3];
    static readonly int delay = Environment.GetEnvironmentVariable("WIRELAB_HOLD_FIRST") == "1" ? 400 : 0;
    static int count;

    int id;
    long start, due, fired, callback, reading, observed, printing, printed, settled;
    internal long Arm, Armed;
    string result = "", outcome = "";

    // The client waits for "reading" before opening the next socket. Bind the
    // ID at body start and carry this same instance through dispatch and Settle.
    internal void Begin(long timestamp, TimeSpan limit)
    {
        id = Interlocked.Increment(ref count);
        readers[id - 1] = this;
        start = timestamp;
        due = start + (long)(limit.TotalSeconds * Stopwatch.Frequency);
    }

    // Use the runtime timer, including Change and Dispose, around the actual
    // CancellationTokenSource callback. A token registration would also see
    // cancellations from stop or an elapsed-time check in the body reader.
    public override ITimer CreateTimer(TimerCallback deliver, object? state, TimeSpan dueTime, TimeSpan period) =>
        System.CreateTimer(value =>
        {
            Volatile.Write(ref fired, Stopwatch.GetTimestamp());
            if (id == 1 && delay != 0) Thread.Sleep(delay);
            Volatile.Write(ref callback, Stopwatch.GetTimestamp());
            deliver(value);
        }, state, dueTime, period);

    public void Reading() => reading = Stopwatch.GetTimestamp();
    public void Observed() => observed = Stopwatch.GetTimestamp();

    public void Report(string message)
    {
        result = message;
        printing = Stopwatch.GetTimestamp();
        Console.WriteLine(message);
        printed = Stopwatch.GetTimestamp();
    }

    internal void Settle(Http11.ExchangeOutcome value)
    {
        settled = Stopwatch.GetTimestamp();
        outcome = value.ToString();
    }

    object Snapshot() => new
    {
        id, start, due, arm = Arm, armed = Armed,
        fired = Volatile.Read(ref fired), callback = Volatile.Read(ref callback),
        reading, observed, printing, printed, result, settled, outcome
    };

    // Serialize only after listener shutdown and all three application reports.
    public static void Dump()
    {
        var snapshot = new
        {
            frequency = Stopwatch.Frequency, delay_ms = delay,
            arm = Grace.Arm, armed = Grace.Armed, callback = Volatile.Read(ref Grace.callback),
            readers = Array.ConvertAll(readers, reader => reader?.Snapshot())
        };
        var path = Environment.GetEnvironmentVariable("WIRELAB_READER_TRACE");
        string json = JsonSerializer.Serialize(snapshot);
        if (path == null) Console.Error.WriteLine(json);
        else File.WriteAllText(path, json);
    }
}
