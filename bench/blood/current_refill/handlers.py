"""Repeat the ordinary second-waiter comparison after #356 landed."""
from hashlib import sha256
from pathlib import Path
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests.library import received
from tests.server.admission.handover.window.watch.batch.replay import sockets
from ..one_waiter.capture import burst, handover
from . import build, window


PIN = "c4b7d29c6e9832e9855e93d9be8c421b3bb17ba0"


def compile_examples(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for arm in ("stock", "bounded"):
        with TemporaryDirectory() as tmp, patch.object(build, "PIN", PIN):
            root = Path(tmp)
            build.prepare(root, arm)
            db = root/"db"
            db.mkdir()
            for path, name in (("examples/blood", arm), ("tests/library/blood", arm+"_checks")):
                for args in (["check"], ["lint"], ["build", "-o", folder/name]):
                    subprocess.run(["blood", "--db", db, *args], cwd=root/path, check=True)
                print(name, sha256((folder/name).read_bytes()).hexdigest(), flush=True)


def handoffs(folder):
    window.require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0 and 1")
    for arm in ("stock", "bounded"):
        os.sched_setaffinity(0, {0, 1})
        binary = folder/arm
        verdict = handover(binary, None)
        print(arm, verdict)
        row = dict(slots=24, waiting=1, **burst(binary, 24, 1))
        print(arm, row)
        sockets(row, 24, 1)
        expected = list(range(3 if arm == "stock" else 1))
        window.require(row["closed"] == expected and verdict["result"] is None, "unexpected handover")


def check(folder):
    window.require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0 and 1")
    for arm in ("stock", "bounded"):
        binary = folder/(arm+"_checks")
        print(arm, sha256((folder/arm).read_bytes()).hexdigest(), sha256(binary.read_bytes()).hexdigest())
        received.check("blood", [str(binary), "--receive"])
    for arm in ("stock", "bounded", "bounded", "stock"):
        binary = folder/arm
        for case in ("return", "quiet"):
            row = window.observe(binary, case)
            window.require(row["waiter_ok"] and len(row["checked"]) == 7, "waiter or survivors")
            print(arm, case, row["passed"], round(row["duration_ms"], 3), row.get("reuse_error"))
            window.require(row["passed"] == (arm == "bounded" or case == "quiet"), "unexpected verdict")


if __name__ == "__main__":
    {"build": compile_examples, "check": check, "handoffs": handoffs}[sys.argv[2]](Path(sys.argv[1]).resolve())
