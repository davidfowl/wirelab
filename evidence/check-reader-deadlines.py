"""Show why a single stalled upload cannot test independent reader deadlines."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "conformance"))
from shutdown import schedule


def build(work):
    shutil.copy(ROOT / "global.json", work)
    for folder in ("src/csharp", "tests/library/csharp"):
        shutil.copytree(ROOT / folder, work / folder, ignore=shutil.ignore_patterns("bin", "obj"))

    # Each schedule starts a fresh process. Only nonempty uploads participate,
    # so the bodyless probes cannot become the first reader. Keep the original
    # clocks and grace timer, but let the oldest reader cancel the others.
    path = work / "src/csharp/Server.cs"
    source = path.read_text()
    timer = "CancellationTokenSource? bodyTimer;"
    arm = "timeout.CancelAfter(BodyLimit);"
    if source.count(timer) != 1 or source.count(arm) != 1:
        raise ValueError("Expected one body timer and one arming site")
    source = source.replace(timer, timer + "\n    static CancellationTokenSource? firstReader;")
    path.write_text(source.replace(arm, """using var shared = handling == BodyHandling.Pull && hasPayload &&
                    Interlocked.CompareExchange(ref firstReader, timeout, null) is { } first
                    ? first.Token.UnsafeRegister(static state => ((CancellationTokenSource)state!).Cancel(), timeout)
                    : default;
                timeout.CancelAfter(BodyLimit);"""))
    subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release",
                    "--disable-build-servers", "-v:q"], cwd=work, check=True, timeout=180)
    return ["dotnet", str(work / "tests/library/csharp/bin/Release/net11.0/Checks.dll"), "--shutdown"]


def check(command):
    for phase in ("read", "trailers"):
        schedule(command, phase, False, deadline=True)
        print(f"Shared cancellation passed shutdown.{phase}.deadline", flush=True)

    for phase in ("olderFixed", "olderTrailers"):
        for expire in (False, True):
            try:
                schedule(command, phase, expire)
            except ValueError as error:
                if str(error) != "younger reader failed at the older body deadline":
                    raise
                print(f"caught {phase}, expire={expire}: {error}", flush=True)
            else:
                raise RuntimeError(f"Shared cancellation passed {phase}, expire={expire}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(build(Path(tmp)))
