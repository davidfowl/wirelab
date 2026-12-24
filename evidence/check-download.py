"""Move 205 enforcement past the first write in an isolated .NET 11 build."""
from pathlib import Path
from runpy import run_path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from conformance import download


def observe(app, line):
    result = subprocess.run(["dotnet", app, "--download"], input=(line + "\n").encode("ascii"),
                            stdout=subprocess.PIPE, check=True, timeout=30)
    return result.stdout.decode("ascii").strip()


def check(work):
    build = run_path(str(ROOT / "evidence/check-client-boundary.py"))
    build["copy_client"](work)
    source = work / "src/csharp/ClientWire.cs"
    code = source.read_text()
    guard = "if (DownloadDestination != null && !MayPublish(status, 1)) clientBodyLimit = 0;"
    if code.count(guard) != 1 or "if (!MayPublish(status, stage?.Length ?? downloaded))" not in code:
        raise ValueError("Missing early or late guard")
    source.write_text(code.replace(guard, ""))
    build["build"](work, "tests/library/csharp")
    probe = Path("tests/library/csharp/bin/Release/net11.0/Checks.dll")
    controls = [c for c in download.schedules() if c[0].startswith(("reset-fixed ", "reset-chunked "))]
    if len(controls) != 2:
        raise ValueError("Missing 205 controls")
    for label, line, expected in controls:
        before = observe(ROOT / probe, line)
        after = observe(work / probe, line)
        if before != expected or before.split()[0] != "failed":
            raise ValueError(f"Unexpected baseline {before}")
        status, prefix, trailers, first, fetched, ready, end = after.split()
        if ((status, prefix, trailers, first, ready, end) !=
                ("failed", download.DATA.hex(), "0", fetched, "refused", "unread")
                or fetched != before.split()[4]):
            raise ValueError(f"Unexpected changed result {after}")
        print(label, "original", before, "changed", after)


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        check(Path(folder) / "late")
