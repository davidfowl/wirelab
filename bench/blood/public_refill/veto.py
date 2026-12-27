"""Remove just the final demand check to see what the public idle suite detects."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from .build import PIN, seat
from .controls import ROOM


def prepare(root):
    dest = seat.prepare(root, "refill", PIN)
    path = dest/"src/blood/room.blood"
    source = path.read_text()
    if sha256(source.encode()).hexdigest() != ROOM:
        raise ValueError("different watcher")
    # The old negative control. The first and second scans still look
    # for a waiter in this version. Keep every time and age test.
    path.write_text(seat.change(source, " || !has_queued_peer(listener) {", " {"))
    return dest


def build(root):
    folder = prepare(root)/"examples/blood"
    with TemporaryDirectory() as db:
        subprocess.run(["blood", "--db", db, "build", "-o", "hello"], cwd=folder, check=True)
    print("hello", sha256((folder/"hello").read_bytes()).hexdigest())


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
