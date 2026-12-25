"""Does the old single-listener stop check detect a full reset?"""
from pathlib import Path
import shutil
import subprocess
import tempfile

from tests.library.body_budget import Peer, Servers, THREE, stopped
from .run import CAPACITY, SCHEDULES, fixed

ROOT = Path(__file__).resolve().parents[4]


def build(work, reset):
    for directory in ("src/blood", "tests/library/blood"):
        shutil.copytree(ROOT / directory, work / directory, ignore=shutil.ignore_patterns("checks", "wire"))
    (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
    if reset:
        path = work / "src/blood/shutdown.blood"
        text = path.read_text()
        end = "    if control.is_cancelled() { .TimedOut } else { .Drained }"
        if text.count(end) != 1:
            raise ValueError("cannot find unique listener join")
        path.write_text(text.replace(end, """    let missing = budget.capacity - budget.available()
    if missing > 0 { budget.free.release(missing) }
""" + end))
    app = work / "tests/library/blood"
    subprocess.run(["blood", "build", "-o", "checks"], cwd=app, check=True, timeout=180)
    return [str(app / "checks"), "--body-budget"]


def probe(command, charge, held, reset):
    with Servers(command, CAPACITY, False) as servers:
        first, second, host, observer = servers.ports[:4]
        with Peer(host, fixed(held)) as survivor, Peer(first, fixed(charge)) as stopping:
            survivor.expect("survivor", 100)
            stopping.expect("stopping", 100)
            if servers.report("free", observer) != 0:
                raise ValueError("expected two live reservations")
            servers.stop()
            available = servers.report("free", observer)
            with Peer(second, THREE) as other:
                status = other.status()
            expected = (CAPACITY, 100) if reset else (CAPACITY - held, 503)
            if (available, status) != expected:
                raise ValueError((available, status, expected))
            print(f"{charge}+{held}, reset={reset}, available={available}, three-byte response={status}")


if __name__ == "__main__":
    for reset in (False, True):
        with tempfile.TemporaryDirectory() as folder:
            command = build(Path(folder), reset)
            with Servers(command, CAPACITY, False) as servers:
                stopped(servers)
                print(f"single charged listener passed, reset={reset}")
            for charge, held in SCHEDULES:
                probe(command, charge, held, reset)
