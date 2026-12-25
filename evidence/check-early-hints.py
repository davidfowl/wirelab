"""Deliver the final response just before, at and after the original hint deadline."""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CHECKS = Path("tests/library/csharp")


def replace(path, old, new):
    source = path.read_text()
    if source.count(old) != 1:
        raise ValueError(f"Expected one {old} in {path}")
    path.write_text(source.replace(old, new))


def check(work):
    shutil.copy(ROOT / "global.json", work)
    for folder in (Path("src/csharp"), CHECKS):
        shutil.copytree(ROOT / folder, work / folder, ignore=shutil.ignore_patterns("bin", "obj"))

    # Keep the actual deadline comparison, serialization and call sites.
    # No real timer fires while the synthetic clock advances.
    clock = work / "src/csharp/HttpResponseBody.cs"
    now = '(long)AppContext.GetData("Http11.HintClock")!'
    replace(clock, "Stopwatch.GetTimestamp()", now)
    replace(clock, "Stopwatch.GetElapsedTime(start)", f"TimeSpan.FromTicks({now} - start)")
    replace(clock, "lifetime.CancelAfter(limit);", "lifetime.CancelAfter(Timeout.Infinite);")
    replace(work / CHECKS / "Program.cs", "EarlyHintsChecks.Check();", "EarlyHintsChecks.CheckClock();")
    for renew in (False, True):
        if renew:
            assign = "deadline = new ResponseDeadline(lifetime, options.WriteTimeout);"
            replace(work / "src/csharp/Application.cs", "if (!hintBudgetStarted) " + assign, assign)
        subprocess.run(["dotnet", "build", CHECKS, "-c", "Release", "--disable-build-servers", "-v:q"],
                       cwd=work, timeout=180, check=True)
        result = subprocess.run(["dotnet", CHECKS / "bin/Release/net11.0/Checks.dll", "early-hints"],
                                cwd=work, text=True, capture_output=True, timeout=30)
        if renew:
            if not result.returncode or "InvalidDataException: Wrong final deadline at offset 0" not in result.stderr:
                raise AssertionError(result.stdout + result.stderr)
            print("Renewing the clock for the final response failed at equality.")
        elif result.returncode or "offsets -1, 0, 1" not in result.stdout:
            raise AssertionError(result.stdout + result.stderr)
        else:
            print(result.stdout.strip())


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(Path(folder))
