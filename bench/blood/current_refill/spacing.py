"""Compare the published #303 scan interval with the integrated listener."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window.watch.batch.qualification.parked.cadence.build import RESCHEDULE
from .build import seat
from .gates import INTEGRATED, burst, require, sockets

BASE = "e19c5f8ac7975a4fa766b0cce6331c048add901c"
PINS = {"integrated": INTEGRATED, "spaced": "15b6a8be9389ef297454277a4b30d7b53ad6ada2fbb0c5f715e33306217a9af8"}
ROOT = Path(__file__).resolve().parents[3]


def candidate(room):
    room = seat.change(room, "    for _ in 0..retirement_budget(eligible) {",
                       "    let budget = retirement_budget(eligible)\n    for _ in 0..budget {")
    room = seat.change(room, """        filled += 1
    }
}""", """        filled += 1
    }
    if filled == 0 || filled != budget || control.retire.is_set() || control.is_stopping() { return }
    if listener.moved.load(.SeqCst) != moved || claim_live(listener.claim.load(.SeqCst), std.sys.Clock.now()) { return }
    if is_full(listener) && has_queued_peer(listener) {
        state.crowd = following_scan(std.sys.Clock.now())
    }
}""")
    # The existing 10 ms negative control must still reach its idle check.
    return room + seat.change(RESCHEDULE, "    finished + (CROWD_INTERVAL_NS - GRACE_NS)",
                              """    if CROWD_INTERVAL_NS <= GRACE_NS { return finished + CROWD_INTERVAL_NS }
    finished + (CROWD_INTERVAL_NS - GRACE_NS)""")


def build(folder):
    build_variants(folder, PINS, lambda name, text: candidate(text) if name == "spaced" else text)


def build_variants(folder, pins, transform, *, prepare=None):
    folder.mkdir(parents=True, exist_ok=True)
    files = subprocess.check_output(["git", "archive", BASE, "*.blood"], cwd=ROOT)
    for name, pin in pins.items():
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["tar", "-xC", root], input=files, check=True)
            if prepare:
                prepare(root)
            db = root/"db"
            db.mkdir()
            room = root/"src/blood/room.blood"
            room.write_text(transform(name, room.read_text()))
            binary = folder/name
            for args in (["check"], ["lint"], ["build", "-o", binary]):
                subprocess.run(["blood", "--db", db, *args], cwd=root/"examples/blood", check=True)
            digest = sha256(binary.read_bytes()).hexdigest()
            print(name, digest, flush=True)
            require(digest == pin, "different listener")


def check(row, name, count):
    require(row["name"] == name and row["sha256"] == PINS[name], "wrong executable")
    sockets(row, 8, count)
    require(row["closed"] == list(range(count)) and row["reused"] == 8, "wrong displacement")


def compare(folder):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0 and 1")
    failed = False
    for count in (8, 1, 7):
        for name in ("integrated", "spaced", "spaced", "integrated"):
            binary = folder/name
            digest = sha256(binary.read_bytes()).hexdigest()
            require(digest == PINS[name], "wrong executable")
            row = dict(name=name, sha256=digest, slots=8, waiting=count)
            try:
                row.update(burst(binary, 8, count))
                check(row, name, count)
            except (AssertionError, ValueError, OSError) as error:
                row["error"] = repr(error)
                failed = True
            require(sha256(binary.read_bytes()).hexdigest() == digest, "binary changed")
            print(json.dumps(row), flush=True)
    return int(failed)


if __name__ == "__main__":
    sys.exit({"build": build, "compare": compare}[sys.argv[1]](Path(sys.argv[2]).resolve()))
