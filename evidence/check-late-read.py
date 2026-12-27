"""Remove each Blood check that follows a successful body read, one at a time.

The schedules must pass on the unmodified library and reject every altered
build with their own assertion. A build failure or a hang is not a catch."""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BODY, SERVER = "src/blood/request_body.blood", "src/blood/application.blood"
RULE = """if std.tasks.scope_cancelled() || std.sys.Clock.now() >= until { fail std.sys.io_of(std.os.ETIMEDOUT, "") }
}

// Shared by buffered"""
CHANGES = {
    "dispatch a late buffered body": (SERVER,
        "if !pull && status == 0 && (req.chunked || req.length > 0) { require_time(exchange.until)? }", ""),
    "publish late bytes": (BODY,
        "{ return .Failed }\n        require_time(until)?\n", "{ return .Failed }\n"),
    "publish a late end of body": (BODY,
        "                cursor.error = 400\n                require_time(until)?\n                cursor.error = 0\n", ""),
    "ignore cancellation": (BODY, RULE, RULE.replace("std.tasks.scope_cancelled() || ", "")),
    "allow the exact deadline": (BODY, RULE, RULE.replace(">= until", "> until")),
    "ignore the clock": (BODY, RULE, RULE.replace(" || std.sys.Clock.now() >= until", "")),
}


def schedules(root):
    checks = root / "tests/library/blood"
    build = subprocess.run(["blood", "build", "-o", "late"], cwd=checks, text=True, capture_output=True, timeout=300)
    if build.returncode:
        raise RuntimeError(build.stdout + build.stderr)
    return subprocess.run(["./late", "--late-reads"], cwd=checks, text=True, capture_output=True, timeout=60)


with tempfile.TemporaryDirectory() as tmp:
    copy = Path(tmp) / "http11"
    for part in ("src/blood", "tests/library/blood"):
        shutil.copytree(ROOT / part, copy / part)
    (copy / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
    result = schedules(copy)
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    print(result.stdout.strip())
    for name, (file, old, new) in CHANGES.items():
        source = (copy / file).read_text()
        if source.count(old) != 1:
            raise RuntimeError(f"cannot apply: {name}")
        (copy / file).write_text(source.replace(old, new))
        result = schedules(copy)
        (copy / file).write_text(source)
        if result.returncode == 0 or "assertion_failed in checks:checks.check_late" not in result.stderr:
            raise RuntimeError(f"not caught: {name}\n{result.stdout}{result.stderr}")
        print("caught:", name)
