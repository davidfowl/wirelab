"""Rebuild the two experimental source trees from the shipping Rattle tree."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..ordinary_body.source import apply, snapshot
from ..report import require

BASE = "86f5cf772401f1ae1345aaa217a3aa62640e39cf"
ROOM = "284eb1551978407398b44fa9fbf4aff2c8009170ff9e5878667122895b820653"
HELD = "8c41344141956dc9a803fe1277eebc51910b5548a58d4f413092ecfef65b4609"


def prepare(tree):
    original = subprocess.check_output(["git", "archive", BASE, "src/rattle"])
    subprocess.run(["tar", "-xC", tree], input=original, check=True)
    files = snapshot(tree)
    apply(tree, "idle_return/idle")
    apply(tree, "keep_one/guard")
    files["src/room.rs"] = ROOM
    require(snapshot(tree) == files, "guarded source")
    apply(tree, "activation/hold")
    files["checks/soak.rs"] = HELD
    require(snapshot(tree) == files, "held source")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        prepare(Path(tmp))
