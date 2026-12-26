"""Alter the Blood body deadline rule and require the virtual-clock schedules to notice.

A body earns one second for every 64 KiB of content received (#101). Each
altered build must fail the schedule its change should break. A build
failure or a hang is not a catch."""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BODY, SERVER, APPLICATION = (f"src/blood/{name}.blood" for name in ("request_body", "server", "application"))
RENEW = "if {} == 0 {{ 0 }} else {{ std.sys.Clock.now() + 1000000000 - until }}"
CHANGES = {
    "let any progress renew a buffered body's whole deadline": (SERVER,
        "let gain = earned_time(received, take, rate)", "let gain = " + RENEW.format("rate"),
        "/buffer chunked=false paced width=1 total=8 "),
    "let any progress renew a streamed body's whole deadline": (BODY,
        "let gain = earned_time(cursor.received, take, cursor.rate)", "let gain = " + RENEW.format("cursor.rate"),
        "/read chunked=false paced width=1 total=8 "),
    "never move a buffered body's deadline": (SERVER, "                until += gain\n", "",
        "/buffer chunked=false split width=1 total=65540 early=65536 at=1999999999 "),
    "never move a streamed body's deadline": (BODY, "        cursor.earned += gain\n        until += gain\n", "",
        "/read chunked=false split width=1 total=65540 early=65536 at=1999999999 "),
    "move the deadline by the declared length": (APPLICATION,
        "begin_phase(mut exchange, .BodyTimeout, deadline(options.body_timeout_ms))",
        "begin_phase(mut exchange, .BodyTimeout, deadline(options.body_timeout_ms) + req.length / BODY_RATE_BYTES * 1000000000)",
        "/buffer chunked=false split width=1 total=65540 early=65535 at=1000000000 "),
    "let bytes that arrive at the deadline earn time": (SERVER,
        "                // Bytes that arrive at or after the deadline earn nothing.\n                require_time(until)?\n", "",
        "/buffer chunked=false split width=1 total=65540 early=65535 at=1000000000 "),
    "let a duplex reply earn more time": (BODY, "    cursor.rate = 0\n", "",
        "/duplex chunked=false split width=1 total=131076 early=131072 at=2000000000 "),
    "forget the earned time when a duplex reply starts": (APPLICATION, "                body_until = exchange.until\n", "",
        "/duplex chunked=false split width=1 total=131076 early=131072 at=1999999999 "),
    "count 32 KiB as 64 KiB": ("src/blood/limits.blood", "priv const BODY_RATE_BYTES: u64 = 65536", "priv const BODY_RATE_BYTES: u64 = 32768",
        "/buffer chunked=false split width=1 total=65540 early=65536 at=2000000000 "),
}


def schedules(root):
    checks = root / "tests/library/blood"
    build = subprocess.run(["blood", "build", "-o", "rate"], cwd=checks, text=True, capture_output=True, timeout=300)
    if build.returncode:
        raise RuntimeError(build.stdout + build.stderr)
    return subprocess.run(["./rate", "--body-rate"], cwd=checks, text=True, capture_output=True, timeout=120)


with tempfile.TemporaryDirectory() as tmp:
    copy = Path(tmp) / "http11"
    for part in ("src/blood", "tests/library/blood"):
        shutil.copytree(ROOT / part, copy / part)
    (copy / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
    result = schedules(copy)
    if result.returncode or "64 body rate schedules passed" not in result.stdout:
        raise RuntimeError(result.stdout + result.stderr)
    print(result.stdout.strip(), flush=True)
    for name, (file, old, new, wanted) in CHANGES.items():
        source = (copy / file).read_text()
        if source.count(old) != 1:
            raise RuntimeError(f"cannot apply: {name}")
        (copy / file).write_text(source.replace(old, new))
        result = schedules(copy)
        (copy / file).write_text(source)
        failures = [line for line in result.stdout.splitlines() if line.startswith("body rate: ")]
        if result.returncode != 1 or not any(wanted in line for line in failures):
            raise RuntimeError(f"not caught: {name}\n{result.stdout}{result.stderr}")
        print(f"caught: {name} ({len(failures)} schedules, first: {failures[0][11:]})", flush=True)
