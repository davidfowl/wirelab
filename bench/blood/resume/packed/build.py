"""Build disposable Blood examples from the same revision and previous cursor edit."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .. import build as previous
from ..build import edit

BASE = "9f587a2d334ac61c63d14bc861f948770e407690"
PLAIN = ("copy", "packed")
TRACE = ("copy", "cursor", "packed", "forget", "recopy")


CODE = """
priv fn save_position(place: u64, start: u64) -> u64 {
    start * 65536 + place
}

priv fn seat_of(position: u64) -> u64 {
    position % 65536
}

priv fn start_of(position: u64) -> u64 {
    position / 65536
}
"""


def pack(wire, variant):
    room = wire / "room.blood"
    shutdown = wire / "shutdown.blood"
    # Rename the field to make any remaining bare reads a compile error.
    code = room.read_text()
    if code.count("let place = guest.place") != 4 or code.count("    line_start: u64 = 0,\n") != 2:
        raise ValueError("unexpected guest layout")
    room.write_text(code.replace("let place = guest.place", "let place = seat_of(guest.position)")
                    .replace("    line_start: u64 = 0,\n", "", 1) + CODE)
    edit(room, ("    place: u64,", "    position: u64,"),
         ("peer: move peer, place, began:", "peer: move peer, position: save_position(place, 0), began:"))
    edit(shutdown,
         ("guest.place, mut visit", "seat_of(guest.position), mut visit"),
         ("guest.line_start = visit.line_start",
          "guest.position = save_position(seat_of(guest.position), visit.line_start)"))
    if variant != "forget":
        edit(shutdown, ("line_start: guest.line_start,", "line_start: start_of(guest.position),"))


def prepare(tree, variant, trace):
    with patch.object(previous, "BASE", BASE):
        example = previous.prepare(tree, "cursor" if variant == "packed" else variant, trace)
    if variant not in ("copy", "cursor"):
        pack(tree / "src/blood", variant)
    return example


def build(root, variant, trace):
    out = root / ("checked" if trace else "plain") / variant
    out.parent.mkdir(parents=True, exist_ok=True)
    # Blood can continue to use another live checkout owning a shared DB.
    with TemporaryDirectory() as tmp:
        tree = Path(tmp)
        example = prepare(tree, variant, trace)
        command = ["blood", "--db", str(tree / "db")]
        if not trace:
            subprocess.run([*command, "test", "idle_tests.blood"], cwd=tree / "src/blood", check=True)
        for args in (["check"], ["lint"], ["build", "-o", str(out)]):
            subprocess.run([*command, *args], cwd=example, check=True)
    print(BASE, variant, trace, previous.digest(out), flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--trace", action="store_true")
    parser.add_argument("--only", choices=TRACE)
    args = parser.parse_args()
    arms = TRACE if args.trace else PLAIN
    if args.only and args.only not in arms:
        parser.error("the controls require --trace")
    root = args.root.resolve()
    for arm in arms:
        if not args.only or arm == args.only:
            build(root, arm, args.trace)
