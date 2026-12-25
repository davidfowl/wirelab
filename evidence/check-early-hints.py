"""Check the C# hint budget and catch two changes to its enforcement."""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CHECKS = Path("tests/library/csharp")


def run(work, failure=None):
    subprocess.run(["dotnet", "build", CHECKS, "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=work, timeout=180, check=True)
    result = subprocess.run(["dotnet", CHECKS / "bin/Release/net11.0/Checks.dll", "early-hints"],
                            cwd=work, text=True, capture_output=True, timeout=30)
    if failure is None:
        if result.returncode or "Early Hints passed count" not in result.stdout:
            raise AssertionError(result.stdout + result.stderr)
        print(result.stdout.strip())
    elif not result.returncode or f"InvalidDataException: {failure}" not in result.stderr:
        raise AssertionError(result.stdout + result.stderr)
    else:
        print(f"Caught {failure}")


def check(work):
    shutil.copy(ROOT / "global.json", work)
    for folder in (Path("src/csharp"), CHECKS):
        shutil.copytree(ROOT / folder, work / folder, ignore=shutil.ignore_patterns("bin", "obj"))

    # The ordinary tests supply a ManualClock through ServerOptions.
    run(work)
    path = work / "src/csharp/Application.cs"
    original = path.read_text()
    assign = "deadline = new ResponseDeadline(lifetime, options.WriteTimeout, clock);"
    guard = "if (response.AfterHints != null)"
    bypass = "while (legacyPeer && response.AfterHints != null) response = await response.AfterHints(token);"
    for old, new, failure in (
        ("if (!hintBudgetStarted) " + assign, assign, "Wrong final deadline at offset 0"),
        (guard, bypass + "\n            " + guard, "Wrong legacy callback count"),
    ):
        if original.count(old) != 1:
            raise ValueError(f"Expected one {old} in {path}")
        path.write_text(original.replace(old, new))
        run(work, failure)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(Path(folder))
