"""Check the full measured and held adapter closures in a disposable archive."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..fixed_stage import source as base
from ..report import require

PIN = "6dbd359be6b2ac850256ec04531ce260af0d4e99"
BODY = "f2bbe73dcfd8d801c203b8a15d53c720d285a6cb6b97d9cbb0cc5e503ee98bbb"


def prepare(tree):
    subprocess.run(["git", "diff", "--exit-code", base.PIN, PIN, "--",
                    "src/rattle", "evidence/check-rattle-plan.py"], check=True)
    archive = subprocess.check_output(["git", "archive", PIN, "src/rattle"])
    subprocess.run(["tar", "-xC", tree], input=archive, check=True)
    original = base.snapshot(tree)
    base.apply(tree, "idle_return/idle")
    base.apply(tree, "keep_one/guard")
    base.apply(tree, "first_reservation/initial")
    expected = original | {"src/room.rs": base.ROOM, "src/request_body.rs": BODY}
    require(base.snapshot(tree) == expected, "initial source")
    base.apply(tree, "activation/hold")
    require(base.snapshot(tree) == expected | {"checks/soak.rs": base.HELD}, "held source")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        prepare(Path(tmp))
