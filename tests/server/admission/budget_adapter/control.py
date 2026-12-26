"""Challenge the shared .NET workload with one private counter per server."""
from pathlib import Path
import shutil
import subprocess
import tempfile

from tests.library.body_budget import ADAPTERS, check
from tests.server.admission.probe import ROOT, instrument


def run(work):
    shutil.copy(ROOT / "global.json", work)
    for directory in ("src/csharp", "tests/library/csharp"):
        shutil.copytree(ROOT / directory, work / directory, ignore=shutil.ignore_patterns("bin", "obj"))
    runtime, assembly, mode = ADAPTERS[".NET 11"]

    def exercise():
        subprocess.run([runtime, "build", "tests/library/csharp", "-c", "Release",
                        "--disable-build-servers", "-v:q"], cwd=work, check=True, timeout=180)
        check([runtime, str(work / assembly), mode], separate_stream=True)

    exercise()
    print("Shared counter passed all nine schedules", flush=True)
    # Use the same capacity in both builds. Only the scope changes.
    instrument(work / "src/csharp/ServerApplication.cs", [
        ("options.BodyBudget ?? new(options.MaxBufferedBodyBytes)",
         "new(options.BodyBudget?.Capacity ?? options.MaxBufferedBodyBytes)")])
    try:
        exercise()
    except AssertionError as error:
        if str(error) != "listeners, chunks need three: status 100, expected 503":
            raise
        print("Rejected private counters at the first cross-listener grant")
    else:
        raise AssertionError("private counters passed the shared workload")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
