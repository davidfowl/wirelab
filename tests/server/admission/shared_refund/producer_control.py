"""Challenge the assumption that a completed write always ends body ownership."""
from pathlib import Path
import shutil
import subprocess
import tempfile

from tests.server.admission.probe import ROOT, instrument

PROBE = Path(__file__).resolve().parent.relative_to(ROOT) / "csharp"
SUITE = Path("tests/library/csharp")


def run(work, project, name, *args):
    result = subprocess.run(["dotnet", "build", project, "-c", "Release",
                             "--disable-build-servers", "-v:q"], cwd=work, timeout=180,
                            capture_output=True, text=True)
    if result.returncode:
        raise ValueError(result.stdout + result.stderr)
    return subprocess.run(["dotnet", project / "bin/Release/net11.0" / name, *args],
                          cwd=work, capture_output=True, text=True, timeout=60)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        shutil.copy(ROOT / "global.json", work)
        for project in (PROBE, SUITE, "src/csharp"):
            shutil.copytree(ROOT / project, work / project, ignore=shutil.ignore_patterns("bin", "obj"))
        result = run(work, PROBE, "Probe.dll")
        if result.returncode:
            raise ValueError(result.stdout + result.stderr)
        print(result.stdout.strip())

        # Drop the application owner only if the writer had to join an
        # outstanding transport operation. Single-owner cases are unchanged.
        instrument(work / "src/csharp/HttpResponseBody.cs", [
            ("if (drain != null) await drain;", """if (drain != null)
                {
                    await drain;
                    wire.PendingApplication = null;
                }""")])
        result = run(work, SUITE, "Checks.dll", "body-budget")
        if result.returncode:
            raise ValueError(result.stdout + result.stderr)
        print("altered library:", result.stdout.strip())

        result = run(work, PROBE, "Probe.dll")
        if (not result.returncode or "producerFirst=True" not in result.stdout or
                "InvalidDataException: Wrong contender outcome for 2 bytes: HTTP/1.1 100 Continue" not in result.stderr):
            raise ValueError(result.stdout + result.stderr)
        print("altered library passed producer-first and granted two extra bytes after write-first")
