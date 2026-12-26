"""Add timestamps to a disposable copy of the .NET adapter and library."""
from pathlib import Path
import shutil
import subprocess
import sys

from tests.server.admission.probe import ROOT, instrument


def build(work: Path, *, instrument_copy=None):
    library = work / "src/csharp"
    app = work / "tests/library/csharp"
    app.mkdir(parents=True)
    shutil.copy(ROOT / "global.json", work)
    shutil.copytree(ROOT / "src/csharp", library, ignore=shutil.ignore_patterns("bin", "obj"))
    shutil.copy(Path(__file__).with_name("Clock.cs"), library / "Http11")
    for name in ("Checks.csproj", "ShutdownProbe.cs"):
        shutil.copy(ROOT / "tests/library/csharp" / name, app)
    (app / "Program.cs").write_text("""MixedClock.Hold = args[0];
await ShutdownProbe.Run(int.Parse(args[1]), int.Parse(args[2]), null);
""")
    instrument(library / "Server.cs", [
        ("deadline.CancelAfter(settings.ShutdownTimeout);", """deadline.Token.Register(() =>
                Volatile.Write(ref MixedClock.CancelCallback, Stopwatch.GetTimestamp()));
            MixedClock.Arm = Stopwatch.GetTimestamp();
            deadline.CancelAfter(settings.ShutdownTimeout);
            MixedClock.Armed = Stopwatch.GetTimestamp();"""),
    ])
    instrument(library / "HttpResponseBody.cs", [
        ("await destination.WriteAsync(bytes, Token);", """bool sent = false;
        try
        {
            await destination.WriteAsync(bytes, Token);
            sent = true;
        }
        finally
        {
            if (bytes.Length == 16 * 1024 * 1024)
                await MixedClock.Transport(bytes.Span[0] - '0', sent, Token);
        }"""),
    ])
    instrument(app / "ShutdownProbe.cs", [
        ('''Console.WriteLine($"{(pending.IsCompletedSuccessfully ? "written" : "interrupted")} {id}");''',
         "await MixedClock.Report(id - '0', pending.IsCompletedSuccessfully);"),
        ('Console.WriteLine($"stopped {result}', 'MixedClock.Dump();\n        Console.WriteLine($"stopped {result}'),
    ])
    if instrument_copy is not None:
        instrument_copy(library, app)
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=app, check=True, timeout=300, stdout=sys.stderr)
    return app / "bin/Release/net11.0/Checks.dll"
