"""Verify the complete Rattle input trees for the two new native publications."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..guarded_residency.source import BASE, HELD, ROOM
from ..ordinary_body.source import apply, snapshot
from ..report import require

PIN = "c50acb2e03f97edd4bb27b78ec9f7f221cb3b2a6"
BODY = "caa3a61a696cbb16a9a696e97d3dc382c0c55ccf695bb0edb739cb41f0b2240f"


def prepare(tree):
    subprocess.run(["git", "diff", "--exit-code", BASE, PIN, "--",
                    "src/rattle", "evidence/check-rattle-plan.py"], check=True)
    archive = subprocess.check_output(["git", "archive", PIN, "src/rattle"])
    subprocess.run(["tar", "-xC", tree], input=archive, check=True)
    files = snapshot(tree)
    apply(tree, "idle_return/idle")
    apply(tree, "keep_one/guard")
    files["src/room.rs"] = ROOM
    require(snapshot(tree) == files, "guard source")
    apply(tree, "fixed_stage/stage")
    files["src/request_body.rs"] = BODY
    require(snapshot(tree) == files, "staged source")
    apply(tree, "activation/hold")
    files["checks/soak.rs"] = HELD
    require(snapshot(tree) == files, "held source")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        prepare(Path(tmp))
