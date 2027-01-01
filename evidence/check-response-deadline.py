"""Remove only the last .NET write check. Check the outcome even if the successor is stopped."""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CHECKS = Path("tests/library/csharp")
DLL = CHECKS / "bin/Release/net11.0/Checks.dll"


def probe(root):
    return subprocess.run(["dotnet", root / DLL, "response-deadline"], cwd=root,
                          text=True, capture_output=True, timeout=60)


def check(work):
    baseline = probe(ROOT)
    baseline.check_returncode()
    print(baseline.stdout.strip())
    shutil.copy(ROOT / "global.json", work)
    for folder in (Path("src/csharp"), Path("src/csharp/Http11"), CHECKS):
        (work / folder).mkdir(parents=True)
        for path in (ROOT / folder).iterdir():
            if path.suffix in (".cs", ".csproj"):
                shutil.copy(path, work / folder)
    path = work / "src/csharp/HttpResponseBody.cs"
    original = path.read_text()
    write = "await destination.WriteAsync(bytes, Token);"
    told = write + "\n        last?.HandedOver();"
    both = told + "\n        Check();"
    if original.count(both) != 1:
        raise ValueError("Missing post-write check")
    path.write_text(original.replace(both, told))
    subprocess.run(["dotnet", "build", "-c", "Release"], cwd=work / CHECKS, check=True, timeout=180)
    result = probe(work)
    expected = "InvalidDataException: Late head write 1, timer=False: Completed=1, expected only Cancelled"
    if not result.returncode or expected not in result.stderr:
        raise AssertionError((result.returncode, result.stdout, result.stderr))
    print("Without the completion check the cancelled HEAD counted as completed.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
