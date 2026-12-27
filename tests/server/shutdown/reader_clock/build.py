"""Trace the three /pull readers on disposable copies of the library and host."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from tests.server.admission.probe import ROOT, instrument


def build(work: Path, *, before_build=None) -> Path:
    work = work.resolve()
    library = work / "src/csharp"
    app = work / "tests/library/csharp"
    app.mkdir(parents=True)
    shutil.copy(ROOT / "global.json", work)
    shutil.copytree(ROOT / "src/csharp", library, ignore=shutil.ignore_patterns("bin", "obj"))
    shutil.copy(Path(__file__).with_name("Clock.cs"), library / "Http11")
    for name in ("Checks.csproj", "ShutdownProbe.cs"):
        shutil.copy(ROOT / "tests/library/csharp" / name, app)
    (app / "Program.cs").write_text(
        "await ShutdownProbe.Run(int.Parse(args[0]), int.Parse(args[1]), int.Parse(args[2]));\n")
    instrument(library / "Application.cs", [
        ("using var lifetime = new CancellationTokenSource(Timeout.InfiniteTimeSpan, settings.TimeProvider);",
         """var trace = new ReaderClock();
        using var lifetime = new CancellationTokenSource(Timeout.InfiniteTimeSpan, trace);"""),
        ("idleSlot = slot, hostCancellation = cancellation", "Trace = trace, idleSlot = slot, hostCancellation = cancellation"),
    ])
    instrument(library / "ServerMetrics.cs", [
        ("bool active;", "bool active;\n    internal ReaderClock Trace = null!;"),
        ("options.Metrics?.Add(outcome);", "Trace.Settle(outcome);\n        options.Metrics?.Add(outcome);"),
    ])
    instrument(library / "HttpRequestBody.cs", [
        ("Wire? owner;", "Wire? owner;\n    public ReaderClock Trace { get; }"),
        ("owner = wire;", "owner = wire;\n        Trace = wire.Trace;"),
    ])
    instrument(library / "Server.cs", [
        ("using var deadline = new CancellationTokenSource(Timeout.InfiniteTimeSpan, settings.TimeProvider);",
         "using var deadline = new CancellationTokenSource(Timeout.InfiniteTimeSpan, ReaderClock.Grace);"),
        ("deadline.CancelAfter(settings.ShutdownTimeout);", """ReaderClock.Grace.Arm = Stopwatch.GetTimestamp();
            deadline.CancelAfter(settings.ShutdownTimeout);
            ReaderClock.Grace.Armed = Stopwatch.GetTimestamp();"""),
        ("bodyStart = clock.GetTimestamp();", """bodyStart = clock.GetTimestamp();
                    if (path == "/pull") Trace.Begin(bodyStart, BodyLimit);"""),
        ("timeout.CancelAfter(BodyLimit);", """Trace.Arm = Stopwatch.GetTimestamp();
                timeout.CancelAfter(BodyLimit);
                Trace.Armed = Stopwatch.GetTimestamp();"""),
    ])
    instrument(app / "ShutdownProbe.cs", [
        ('Console.WriteLine("reading");', 'body.Trace.Reading();\n            Console.WriteLine("reading");'),
        ('Console.WriteLine($"complete {body.Trailers.Count}");',
         'body.Trace.Observed();\n                body.Trace.Report($"complete {body.Trailers.Count}");'),
        ('if (body.IsComplete) throw', 'body.Trace.Observed();\n                if (body.IsComplete) throw'),
        ('Console.WriteLine("failed");', 'body.Trace.Report("failed");'),
        ('Console.WriteLine($"stopped {result}', 'ReaderClock.Dump(static x => System.Text.Json.JsonSerializer.Serialize(x));\n'
                                             '        Console.WriteLine($"stopped {result}'),
    ])
    if before_build is not None:
        before_build(library, app)
    return compile_adapter(app)


def compile_adapter(app):
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=app, check=True, timeout=300, stdout=sys.stderr)
    return app / "bin/Release/net11.0/Checks.dll"


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        build(Path(tmp))
