"""Require the producer-visible assertion on changed native Blood libraries."""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[3]
CLOCK = "        if std.sys.Clock.now() >= output.until { return false }"
STOP = "        if std.tasks.scope_cancelled() { return false }"


def run(host):
    subprocess.run(["blood", "build", "-o", "checks"], cwd=host, timeout=300, check=True)
    return subprocess.run(["./checks", "--response-writes"], cwd=host, timeout=30,
                          capture_output=True, text=True)


def challenge(root):
    for part in ("src/blood", "tests/library/blood"):
        (root / part).mkdir(parents=True)
        for path in (ROOT / part).glob("[!.]*.blood"):
            shutil.copy(path, root / part)
    (root / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
    host = root / "tests/library/blood"
    baseline = run(host)
    if baseline.returncode or "8 producer deadline and 2 cancellation schedules passed" not in baseline.stdout:
        raise RuntimeError(baseline.stdout + baseline.stderr)
    line, = [n for n, text in enumerate((host / "response_writes.blood").read_text().splitlines(), 1)
             if text.strip() == "assert accepted == app.timely"]
    path = root / "src/blood/response_stream.blood"
    source = path.read_text()
    for label, old, new in (("allow equality", CLOCK, CLOCK.replace(">=", ">")),
                            ("omit cancellation", STOP, ""),
                            ("omit both", CLOCK + "\n" + STOP, "")):
        if source.count(old) != 1:
            raise ValueError("cannot apply " + label)
        path.write_text(source.replace(old, new))
        result = run(host)
        if (result.returncode != 101 or "26 response write schedules passed" not in result.stdout
                or "assertion_failed in checks:checks.wire_Handler_for_SegmentApp" not in result.stderr
                or f"response_writes.blood:{line}\n" not in result.stderr):
            raise RuntimeError(f"unexpected outcome for {label}: {result.stdout}{result.stderr}")
        print("caught", label, "at producer assertion", line, flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        challenge(Path(directory))
