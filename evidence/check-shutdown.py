"""Remove both C# admission guards in a temporary build and look for a silent dispatch."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "conformance"))
from shutdown import schedule

with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    shutil.copy(root / "global.json", work)
    for name in ("src/csharp", "tests/library/csharp"):
        shutil.copytree(root / name, work / name, ignore=shutil.ignore_patterns("obj", "bin"))
    source = work / "src/csharp/Server.cs"
    text = source.read_text()
    for guard in ("!draining.IsCancellationRequested && ", "if (draining.IsCancellationRequested) return;"):
        if text.count(guard) != 1:
            raise ValueError(f"expected one gate matching {guard!r}")
        text = text.replace(guard, "")
    source.write_text(text)
    subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release",
                    "--disable-build-servers", "-p:UseSharedCompilation=false"], cwd=work,
                   check=True, timeout=180)
    command = ["dotnet", str(work / "tests/library/csharp/bin/Release/net11.0/Checks.dll"), "--shutdown"]
    try:
        schedule(command, "stream", False)
    except ValueError as error:
        if str(error) != "host control expected b'stopped Drained 0', got b'stopped Drained 1'":
            raise
        print("The response and EOF passed. The host counter caught one late handler call.")
    else:
        raise RuntimeError("Missing witness. Check whether the successor was buffered before stop.")
