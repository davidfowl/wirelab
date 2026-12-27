"""Link the shared download and held adapter to the full staged library."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..fixed_stage import source as base
from ..report import require

PIN = "426c7185aabea4777dbeea4a5cd1175fa2e5b356"
ADAPTER = "92aa445703f712f5d637053b357e1e6c7e56281fed89f870cd3d892d285c0f21"
HELD = "cd24356975f9b98383f0fe8dc66d0bca46d13aff62054c90af2f0cd2c8c640fd"


def prepare(tree):
    subprocess.run(["git", "diff", "--exit-code", base.PIN, PIN, "--",
                    "src/rattle", "evidence/check-rattle-plan.py"], check=True)
    archive = subprocess.check_output(["git", "archive", PIN, "src/rattle"])
    subprocess.run(["tar", "-xC", tree], input=archive, check=True)
    files = base.snapshot(tree)
    for name in ("idle_return/idle", "keep_one/guard", "fixed_stage/stage"):
        base.apply(tree, name)
    files.update({"src/room.rs": base.ROOM, "src/request_body.rs": base.BODY})
    require(base.snapshot(tree) == files, "different staged source")
    for name, digest in (("worker_frames/shared", ADAPTER), ("activation/hold", HELD)):
        base.apply(tree, name)
        require(base.snapshot(tree) == files | {"checks/soak.rs": digest}, name)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        prepare(Path(tmp))
