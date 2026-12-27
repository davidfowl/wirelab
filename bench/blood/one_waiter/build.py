"""Compile the native example and exact handover faults in separate workspaces."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from tests.server.admission.handover.check import CONTROLS
from ..public_refill import veto
from ..return_seat import build as seat

PIN = "2164d6013c05ae68da8fdc894a9d5766e6bee9d7"
ARMS = ("stock", "refill", "veto")
CHANGES = CONTROLS["blood"]
FAULTS = {f"fault{i}": key for i, key in enumerate(CHANGES)}


def prepare(base, arm):
    if arm == "veto":
        # Use the exact historical fault, including its pinned source.
        return veto.prepare(base)
    if arm not in ARMS and arm not in FAULTS:
        raise ValueError(arm)
    root = seat.prepare(base, "stock" if arm == "stock" else "refill", PIN)
    if arm in FAULTS:
        name, old, new, _ = CHANGES[FAULTS[arm]]
        path = root/name
        path.write_text(seat.change(path.read_text(), old, new))
    return root


def build(folder, arm):
    output = folder/arm
    if output.exists():
        raise FileExistsError(output)
    with TemporaryDirectory() as tmp:
        app = prepare(Path(tmp), arm)/"examples/blood"
        db = Path(tmp)/"db"
        for args in (["check"], ["lint"], ["build", "-o", str(output)]):
            subprocess.run(["blood", "--db", db, *args], cwd=app, check=True)
    print(arm, sha256(output.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    dest = Path(sys.argv[1]).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    for arm in sys.argv[2:] or [*ARMS, *FAULTS]:
        build(dest, arm)
