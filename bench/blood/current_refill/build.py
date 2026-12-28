"""Build three disposable listeners against the same shipping tree."""
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..return_seat import build as seat

PIN = "e97c19116c06a5eaff883df6c3e7c0f90c47b65a"
WATCH = "946682be53e3a80f6c4fbc7025cb875dd7c163420beb974ace75e8b4f2e1b2ec"
ARMS = ("stock", "refill", "veto")


def prepare(root, name):
    if name not in ARMS:
        raise ValueError(name)
    data = subprocess.check_output(["git", "archive", PIN, "*.blood"], cwd=seat.ROOT)
    subprocess.run(["tar", "-xC", root], input=data, check=True)
    if name == "stock":
        return
    patch = Path(__file__).with_name("watch.patch")
    subprocess.run(["git", "apply", "--unidiff-zero", patch], cwd=root, check=True)
    room = root/"src/blood/room.blood"
    if sha256(room.read_bytes()).hexdigest() != WATCH:
        raise ValueError("different watch")
    if name == "veto":
        check = "        if !has_queued_peer(listener) { return }\n"
        room.write_text(seat.change(room.read_text(), check, ""))
    idle = root/"src/blood/idle.blood"
    text = seat.change(idle.read_text(), seat.CHECK,
                       "    let observed = listener.room.table.with { table => table.departures }\n"
                       "    if !is_full(listener) { return false }\n" + seat.CHECK)
    idle.write_text(seat.change(text, seat.PUBLISH, seat.COMMIT) + seat.HELPER)


def build(out, name):
    with TemporaryDirectory() as directory:
        root = Path(directory)
        prepare(root, name)
        example = root/"examples/blood"
        db = root/"db"
        db.mkdir()
        for args in (["check"], ["lint"], ["build", "-o", "probe"]):
            subprocess.run(["blood", "--db", db, *args], cwd=example, check=True)
        out.mkdir(parents=True, exist_ok=True)
        shutil.copy2(example/"probe", out/name)
        print(name, sha256((out/name).read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    for arm in ARMS:
        build(Path(sys.argv[1]), arm)
