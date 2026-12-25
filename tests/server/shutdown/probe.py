"""Build a private copy of the real C# shutdown adapter and instrument one writer."""
from pathlib import Path
import shutil
import subprocess
import sys

from tests.server.admission.probe import ROOT, instrument


def build(work: Path) -> Path:
    work = work.resolve()
    library = work / "src/csharp"
    app = work / "tests/library/csharp"
    app.mkdir(parents=True)
    shutil.copy(ROOT / "global.json", work)
    shutil.copytree(ROOT / "src/csharp", library, ignore=shutil.ignore_patterns("bin", "obj"))
    shutil.copy(Path(__file__).with_name("StopTrace.cs"), library / "Http11")
    for name in ("Checks.csproj", "ShutdownProbe.cs"):
        shutil.copy(ROOT / "tests/library/csharp" / name, app)
    (app / "Program.cs").write_text("""StopTrace.DelayMs = int.Parse(args[0]);
StopTrace.DelayAt = args[1];
StopTrace.GraceMs = int.Parse(args[3]);
await ShutdownProbe.Run(int.Parse(args[2]), StopTrace.GraceMs, null);
""")
    instrument(library / "Server.cs", [
        ("var idle = new IdleSlots", """StopTrace.Workers = new StopTrace.Worker[settings.MaxConnections];
        var idle = new IdleSlots"""),
        ("using var socket = accepted;", """var timing = StopTrace.Workers[index] = new StopTrace.Worker(accepted);
                using var afterDispose = new StopTrace.Worker.Mark(timing, true);
                using var socket = accepted;
                using var beforeDispose = new StopTrace.Worker.Mark(timing, false);"""),
        ("await RunAsync(stream, settings, createApplication, abort, draining, slot);", """
                    try { await RunAsync(stream, settings, createApplication, abort, draining, slot); }
                    finally { timing.SessionDone = Stopwatch.GetTimestamp(); }""".lstrip()),
        ("idle.Release(slot);", """var timing = StopTrace.Workers[index];
                        await timing.BeforeRelease(abort.IsCancellationRequested);
                        idle.Release(slot);
                        timing.Released = Stopwatch.GetTimestamp();"""),
        ("async Task Serve(Socket accepted)", """if (StopTrace.Workers[index] is { } worker)
                worker.Exited = Stopwatch.GetTimestamp();

            async Task Serve(Socket accepted)"""),
        ("await Task.WhenAll(slots);", """await Task.WhenAll(slots);
        StopTrace.WorkersJoined = Stopwatch.GetTimestamp();"""),
        ("deadline.CancelAfter(settings.ShutdownTimeout);", """
            deadline.Token.Register(() => StopTrace.CancelCallback = Stopwatch.GetTimestamp());
            StopTrace.Arm = Stopwatch.GetTimestamp();
            deadline.CancelAfter(settings.ShutdownTimeout);
            StopTrace.Armed = Stopwatch.GetTimestamp();""".lstrip()),
        ("return deadline.IsCancellationRequested ? ShutdownResult.TimedOut : ShutdownResult.Drained;",
         """StopTrace.Joined = Stopwatch.GetTimestamp();
        return deadline.IsCancellationRequested ? ShutdownResult.TimedOut : ShutdownResult.Drained;"""),
    ])
    instrument(library / "HttpResponseBody.cs", [
        ("buffer.Dispose();", """StopTrace.BufferStart = Stopwatch.GetTimestamp();
                buffer.Dispose();
                StopTrace.BufferEnd = Stopwatch.GetTimestamp();"""),
        ("await destination.WriteAsync(bytes, Token);", """try { await destination.WriteAsync(bytes, Token); }
        finally
        {
            // The single 16 MiB body is the only large write in this schedule.
            if (bytes.Length == 16 * 1024 * 1024) StopTrace.TransportDone = Stopwatch.GetTimestamp();
        }"""),
    ])
    instrument(app / "ShutdownProbe.cs", [
        ("using Http11;", "using Http11;\nusing System.Diagnostics;"),
        ("var writes = outstanding.ToArray();",
         "StopTrace.Received = Stopwatch.GetTimestamp();\n        var writes = outstanding.ToArray();"),
        ("if (id != 'w')", "StopTrace.WriteObserved = Stopwatch.GetTimestamp();\n                if (id != 'w')"),
        ("var result = await listener;", "var result = await listener;\n        StopTrace.Returned = Stopwatch.GetTimestamp();"),
        ('Console.WriteLine($"stopped {result}', 'StopTrace.BeforeReport();\n        Console.WriteLine($"stopped {result}'),
    ])
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=app, check=True, timeout=300, stdout=sys.stderr)
    return app / "bin/Release/net11.0/Checks.dll"
