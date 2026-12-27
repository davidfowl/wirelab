"""Four diagnostic combinations of the two existing pauses, plus an ordinary example."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..public_refill.build import PIN, prior, seat

PLAIN = "refill"
BOTH = "pair_delay_trace"
# First hold runs after a completed poll. Second runs before recording refill.
HOLDS = {"pair_none_trace": (False, False), "pair_scan_trace": (True, False),
         "pair_fill_trace": (False, True), BOTH: (True, True)}


def prepare(root, name):
    dest = seat.prepare(root, PLAIN, PIN)
    if name == PLAIN:
        return dest
    prior.instrument(dest, True, True)
    room = dest/"src/blood/room.blood"
    start, middle, end = room.read_text().split(prior.HOLD)
    if "if state.pause_scan" not in start or "let finished =" not in end:
        raise ValueError("changed delay placement")
    scan, fill = HOLDS[name]
    room.write_text(start + prior.HOLD * scan + middle + prior.HOLD * fill + end)
    return dest


def build(folder, name):
    binary = folder/name/"examples/blood/probe"
    binary.parent.mkdir(parents=True)
    with TemporaryDirectory() as tmp:
        app = prepare(Path(tmp), name)/"examples/blood"
        for args in (["check"], ["lint"], ["build", "-o", binary]):
            subprocess.run(["blood", "--db", Path(tmp)/"db", *args], cwd=app, check=True)
    print(name, sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    for arm in (PLAIN, *HOLDS):
        build(Path(sys.argv[1]).resolve(), arm)
