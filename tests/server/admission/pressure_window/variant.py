"""Give replied slots extra time only at the start of observed pressure."""
from tests.server.admission.probe import instrument
from tests.server.admission.reply_floor import variant as permanent


def apply(lib, *, trace=False):
    permanent.apply(lib)
    source = lib / "IdleSlots.cs"
    marker = ""
    if trace:
        marker = """
        Console.Error.WriteLine($"busy {System.Diagnostics.Stopwatch.GetTimestamp()} -1 0 window {pressure.Value} {now}");"""
    instrument(source, [
        ("async Task Watch()\n    {", "async Task Watch()\n    {\n        long? pressure = null;"),
        ("CloseLongestIdle();", "CloseLongestIdle(ref pressure);"),
        ("else continuation = null;", "else { continuation = null; pressure = null; }"),
        ("void CloseLongestIdle()", "void CloseLongestIdle(ref long? pressure)"),
        ("long latest = stamps.Now() - IntervalMs;", """long now = stamps.Now();
        pressure ??= now;""" + marker + """
        bool grace = now - pressure.Value < 500;
        long latest = now - IntervalMs;
        // Only cross this boundary once per uninterrupted pressure run.
        // A page started with the higher floor can have skipped older peers.
        if (!grace && continuation is { } prior &&
            prior.Cutoff + IntervalMs - pressure.Value < 500)
            continuation = null;"""),
        ("(slots[i].Replied ? 200 : 0)", "(grace && slots[i].Replied ? 200 : 0)"),
    ])
