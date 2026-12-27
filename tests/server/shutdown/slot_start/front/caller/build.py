"""Use one instrumented binary for direct, scheduled and delayed calls."""
from pathlib import Path
import sys
from unittest.mock import patch

from ...run import build, instrument
from .. import variants

phases = variants.phases


def caller(src, app):
    phases(src, app)
    instrument(app, [
        ("static void Main()", """static readonly string Caller =
        Environment.GetEnvironmentVariable("WIRELAB_CALLER") ?? throw new InvalidOperationException();

    static void Main()"""),
        ("""long start = Stopwatch.GetTimestamp();
        var serving = HttpServer.ListenGracefullyAsync(listener, options, Handle, stop.Token);""",
         """long entry = 0, invoke = 0, finish = 0;
        Task<ShutdownResult> Launch()
        {
            entry = Stopwatch.GetTimestamp();
            if (Thread.CurrentThread.IsThreadPoolThread != (Caller != "async"))
                throw new InvalidOperationException("Wrong launcher");
            if (Caller == "delay") Thread.Sleep(25);
            invoke = Stopwatch.GetTimestamp();
            var owner = HttpServer.ListenGracefullyAsync(listener, options, Handle, stop.Token);
            finish = Stopwatch.GetTimestamp();
            return owner;
        }
        long start = Stopwatch.GetTimestamp();
        // Only the dedicated host waits for the call to return its inner task.
        // It keeps the original stop and join sequence for that task.
        var serving = Caller switch
        {
            "async" => Launch(),
            "worker" or "delay" => Task.Factory.StartNew(Launch, CancellationToken.None,
                TaskCreationOptions.DenyChildAttach, TaskScheduler.Default).GetAwaiter().GetResult(),
            _ => throw new InvalidOperationException()
        };"""),
        ("returned, done, joined,", "returned, done, joined, entry, invoke, finish,"),
        ("new { queued, slots", "new { caller = Caller, queued, slots"),
    ])


if __name__ == "__main__":
    with patch.object(variants, "phases", caller):
        print(build(Path(sys.argv[1]).resolve(), "Listener", "async-phases"))
