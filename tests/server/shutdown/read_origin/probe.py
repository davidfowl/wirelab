"""Build a private one-reader copy of the shutdown adapter and library."""
from pathlib import Path
import shutil
import subprocess

from tests.server.admission.probe import ROOT, instrument


def build(work: Path) -> Path:
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    app, library = work / "tests/library/csharp", work / "src/csharp"
    shutil.copy(ROOT / "global.json", work)
    for folder in (app, library):
        shutil.copytree(ROOT / folder.relative_to(work), folder,
                        ignore=shutil.ignore_patterns("bin", "obj"))
    shutil.copy(Path(__file__).with_name("ReadTrace.cs"), library / "Http11")
    (app / "Program.cs").write_text("""if (args.Length != 5)
    throw new ArgumentException("Expected log timerMs port graceMs bodyMs");
ReadTrace.Configure(args[0], int.Parse(args[1]));
await ShutdownProbe.Run(int.Parse(args[2]), int.Parse(args[3]), int.Parse(args[4]));
""")
    instrument(library / "Server.cs", [
        ("bodyStart = clock.GetTimestamp();", "bodyStart = clock.GetTimestamp();"),
        ("timeout.CancelAfter(BodyLimit);", """if (handling == BodyHandling.Pull && path == "/pull")
                    ReadTrace.Arm(timeout, clock, bodyStart, BodyLimit);
                else timeout.CancelAfter(BodyLimit);"""),
    ])
    instrument(app / "ShutdownProbe.cs", [
        ("stop.Cancel();", "ReadTrace.Stopping(); stop.Cancel();"),
        ('Console.WriteLine("reading");', 'ReadTrace.Reading(); Console.WriteLine("reading");'),
        ("offset += n;", "ReadTrace.Progress(); offset += n;"),
        ('if (body.IsComplete) throw new InvalidDataException("Cancelled read reached end");',
         'ReadTrace.Caught(); if (body.IsComplete) throw new InvalidDataException("Cancelled read reached end");'),
        ('Console.WriteLine("failed");', 'ReadTrace.Failed(); Console.WriteLine("failed"); ReadTrace.Published();'),
    ])
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q", f"-p:PathMap={work}=/src"],
                   cwd=app, check=True, timeout=240)
    return app / "bin/Release/net11.0/Checks.dll"
