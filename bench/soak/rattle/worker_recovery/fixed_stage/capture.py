"""Repeat §650 with the same guard on both sides of the fixed reservation."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..guarded_residency import capture as previous
from ..report import require

HERE = Path(__file__).parent
ARMS = ("guarded", "stage")


def pins():
    old = previous.pins()
    lines = [line.split() for line in (HERE / "hashes").read_text().splitlines()]
    hashes = {name: digest for digest, name in lines}
    require(set(hashes) == {*ARMS, "hold", "launch"} and len(set(hashes.values())) == len(lines) == 4
            and all(len(h) == 64 and bytes.fromhex(h).hex() == h for h in hashes.values()),
            "expected four distinct publications")
    require(hashes["guarded"] == old["guarded"] and hashes["launch"] == old["launch"]
            and hashes["stage"] not in old.values() and hashes["hold"] not in old.values(),
            "wrong guard, stage, hold or launcher")
    return hashes


def capture(root, out, reverse):
    hashes = pins()
    with patch.object(previous, "ARMS", ARMS), patch.object(previous, "pins", lambda: hashes):
        return previous.capture(root, out, reverse)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture(args.root.resolve(), args.dest, args.reverse))
