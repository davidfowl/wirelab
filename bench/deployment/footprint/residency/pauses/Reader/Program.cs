using System.Reflection;
using Microsoft.Diagnostics.Tracing;
using Microsoft.Diagnostics.Tracing.Parsers.Clr;
using System.Text.Json;

if (args.Length != 1) return 2;
try
{
    using var source = new EventPipeEventSource(args[0]);
    var intervals = new List<long[]>();
    var starts = new List<long[]>();
    long? suspended = null;
    bool forGC = false;
    long previous = 0;

    // Keep raw Linux QPC ticks. TimeStampRelativeMSec would give each
    // trace a different origin. The driver checks its own clock bounds.
    long Timestamp(TraceEvent e)
    {
#pragma warning disable CS0618
        long time = e.TimeStampQPC;
#pragma warning restore CS0618
        if (time <= 0 || time < previous) throw new InvalidDataException();
        return previous = time;
    }

    // Restart has no reason. Pair every suspension before filtering so
    // a non-GC restart cannot accidentally close a GC interval.
    source.Clr.GCSuspendEEStart += e =>
    {
        if (suspended.HasValue) throw new InvalidDataException();
        suspended = Timestamp(e);
        forGC = e.Reason is GCSuspendEEReason.SuspendForGC or GCSuspendEEReason.SuspendForGCPrep;
    };
    source.Clr.GCRestartEEStop += e =>
    {
        long end = Timestamp(e);
        if (suspended is not long start || end <= start) throw new InvalidDataException();
        if (forGC) intervals.Add([start, end]);
        suspended = null;
    };
    source.Clr.GCStart += e =>
    {
        if (e.Depth is < 0 or > 2) throw new InvalidDataException();
        // TraceEvent 3.2.5 lacks a name for reason 17 in the forced
        // control. Preserve the runtime value for independent replay.
        starts.Add([Timestamp(e), e.Depth, (int)e.Reason]);
    };

    if (!source.Process() || suspended.HasValue) return 1;
    if (source.EventsLost != 0) return 3;
    // TraceEvent 3.2.5 keeps the frequency from the trace header internal.
    // Reject a changed reader API instead of assuming the host clock rate.
    var frequency = typeof(TraceEventSource).GetProperty("QPCFreq",
        BindingFlags.Instance | BindingFlags.NonPublic);
    if (frequency?.GetValue(source) is not long ticksPerSecond || ticksPerSecond != 1_000_000_000) return 4;
    Console.WriteLine(JsonSerializer.Serialize(new
    {
        eventsLost = source.EventsLost,
        ticksPerSecond,
        intervals,
        starts
    }));
    return 0;
}
catch (Exception)
{
    // Trace reader exceptions may contain paths or event payloads.
    return 1;
}
