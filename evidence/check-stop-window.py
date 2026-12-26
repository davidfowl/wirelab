"""Stop on either side of the C# admission sample, without racing a timer."""
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]


def build(work, source):
    # Intercept just the first read after retiring the partial-head wakeup.
    # A second read, if present, must see the real, now cancelled token.
    gate = "if (draining.IsCancellationRequested)"
    # The borrowed listener asks the same question earlier (#274).
    before, wakeup, after = source.partition("pendingHead.Dispose();")
    if not wakeup or "pendingHead.Dispose();" in after or not after.lstrip().startswith(gate):
        raise ValueError("Expected one admission decision after head validation")
    probe = '((Func<CancellationToken, bool>)AppContext.GetData("Http11.SampleStop")!)(draining)'
    instrumented = before + wakeup + after.replace(gate, gate.replace("draining.IsCancellationRequested", probe), 1)
    (work / "src/csharp/Server.cs").write_text(instrumented)
    subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release",
                    "--disable-build-servers", "--verbosity", "quiet"], cwd=work, check=True, timeout=180)


def check(work, side, failure=None):
    result = subprocess.run(["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll",
                             "--stop-window", side], cwd=work, capture_output=True, text=True, timeout=20)
    if result.returncode != int(failure is not None) or result.stderr.strip() != (failure or ""):
        raise RuntimeError(f"Stop {side} admission returned {result.returncode}: {result.stdout}{result.stderr}")
    print(f"Stop {side} admission:", f"caught altered build ({failure})" if failure else "passed")


with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    shutil.copy(root / "global.json", work)
    for name in ("src/csharp", "tests/library/csharp"):
        shutil.copytree(root / name, work / name, ignore=shutil.ignore_patterns("bin", "obj"))
    original = (work / "src/csharp/Server.cs").read_text()
    build(work, original)
    check(work, "before")
    check(work, "after")

    settle = "Settle(ExchangeOutcome.Cancelled);"
    if original.count(settle) != 1:
        raise ValueError("Expected one cancellation outcome at admission")
    build(work, original.replace(settle, ""))
    check(work, "before", "admission: Rejected was 1, expected 0. All: Rejected=1")

    # Recreate the former two reads. The first admits, the second returns.
    build(work, original.replace(settle, settle + """
                }
                if (draining.IsCancellationRequested)
                {"""))
    check(work, "after", "Handler calls: 0, expected 1")
