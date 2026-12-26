"""Does stopping inside the second handler hide a third worker?"""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from .run import HERE, ROOT, check, instrument, require, schedule


def run():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(ROOT / "global.json", work)
        shutil.copytree(ROOT / "src/csharp", work / "src/csharp",
                        ignore=shutil.ignore_patterns("bin", "obj"))
        instrument(work / "src/csharp/Server.cs", [
            ("new IdleSlots(listener, settings.MaxConnections,",
             "new IdleSlots(listener, settings.MaxConnections + 1,"),
            ("new Task[settings.MaxConnections]", "new Task[settings.MaxConnections + 1]"),
        ])
        project = work / HERE.relative_to(ROOT)
        project.mkdir(parents=True)
        shutil.copy(HERE / "Startup.csproj", project)
        source = project / "Program.cs"
        hashes = set()
        for early in (True, False):
            shutil.copy(HERE / "Program.cs", source)
            if early:
                instrument(source, [('if (mode == "stop")', "if (graceful)"),
                                    ('if (mode == "slots")\n            {', 'if (mode == "slots" && !stop.IsCancellationRequested)\n            {')])
            subprocess.run(["dotnet", "build", "-c", "Release", "-v:q"], cwd=project, check=True)
            out = project / "bin/Release/net11.0"
            hashes.add(hashlib.sha256((out / "Http11.dll").read_bytes()).hexdigest())
            proc = subprocess.run(["dotnet", out / "Startup.dll"], cwd=work,
                                  text=True, capture_output=True, timeout=90)
            rows = list(map(json.loads, proc.stdout.splitlines()))
            for row, case in zip(rows, schedule()):
                require((row["mode"], row["length"], row["trial"]) == case, "wrong schedule")
            if early:
                require(proc.returncode == 0 and len(rows) == 24, proc.stderr)
                print("Stopping from the callback missed the extra worker")
            else:
                require(proc.returncode and len(rows) == 22 and
                        "too many active handlers: 3" in proc.stderr, proc.stderr or "missed extra worker")
                for row in rows[:-1]:
                    check(row, False)
                last = rows[-1]
                require(last["peak"] == 3 and [e["id"] for e in last["events"]
                        if e["kind"] == "enter"] == ["a1", "b1", "c1"], "wrong third callback")
                print("Holding both callbacks through return exposed A1, B1 and C1")
        require(len(hashes) == 1, "library changed between controls")


if __name__ == "__main__":
    run()
