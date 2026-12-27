"""Construct the exact ordinary-body tree and check the two deliberate source changes."""
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..report import require
from ..worker_accept import port_check as earlier

PIN = "9cecc42936f2f4982eb39f5a91d2e83d485309de"
LIB = "ca1d6d1c3bb759fc8cde00dc6a93ff3cfae3ecdee0671393cf871e3017e5895d"
STEPS = ("idle_return/idle", "keep_one/guard", "worker_accept/port",
         "worker_accept/prefix", "worker_accept/narrow")


def snapshot(tree):
    root = tree / "src/rattle"
    return {str(p.relative_to(root)): sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def check(tree, original, hold):
    changes = {"src/room.rs": earlier.SOURCES["src/room.rs"], "src/lib.rs": LIB,
               "checks/soak.rs": earlier.ADAPTERS["narrow_hold" if hold else "narrow"]}
    require(original | changes == snapshot(tree), "source scope or digest")


def prepare(tree):
    subprocess.run(["git", "diff", "--exit-code", earlier.PIN, PIN, "--",
                    "src/rattle", "evidence/check-rattle-plan.py"], check=True)
    archive = subprocess.check_output(["git", "archive", PIN, "src/rattle"])
    subprocess.run(["tar", "-xC", tree], input=archive, check=True)
    original = snapshot(tree)
    for name in STEPS:
        apply(tree, name)
    check(tree, original, False)
    return original


def apply(tree, name):
    subprocess.run(["git", "apply", earlier.ROOT / (name + ".patch")], cwd=tree, check=True)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        clean = prepare(root)
        apply(root, "activation/hold")
        check(root, clean, True)
        print("Shipping body, narrow worker loop, measured and held adapters agree")
