// Temporary #279 host. The second handler can finish after its exchange
// settles. ShutdownProbe joins the handler task before writing the snapshot.
using System;
using System.Diagnostics;
using System.Threading.Tasks;

public sealed partial class ReaderClock
{
    const int HoldMilliseconds = 750;
    static readonly string selected = Environment.GetEnvironmentVariable("WIRELAB_SECOND_HOLD") switch
    {
        null or "none" => "none",
        "input" => "input",
        "write" => "write",
        _ => throw new ArgumentException("Expected none, input or write")
    };
    internal bool Second => id == 2;
    long inputDone, holdStart, holdEnd, writeStart, writeDone;

    // Keep the continuation alive across grace cancellation. Don't delay
    // the grace timer, the control pipe or either of the other readers.
    async ValueTask Hold()
    {
        holdStart = Stopwatch.GetTimestamp();
        await Task.Delay(HoldMilliseconds);
        holdEnd = Stopwatch.GetTimestamp();
    }

    public ValueTask InputDone()
    {
        if (!Second) throw new InvalidOperationException("Unexpected trailer reader");
        inputDone = Stopwatch.GetTimestamp();
        return selected == "input" ? Hold() : ValueTask.CompletedTask;
    }

    internal ValueTask BeforeWrite() => selected == "write" ? Hold() : ValueTask.CompletedTask;

    // These bracket ResponseDeadline.WriteAsync, including its checks.
    // A cancelled write can fail before reaching the transport.
    internal void WriteStart() => writeStart = Stopwatch.GetTimestamp();
    internal void WriteDone() => writeDone = Stopwatch.GetTimestamp();
}
