"""Run both §672 fixed schedules with the same staging rule on each side."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..fixed_stage.capture import pins as earlier
from ..report import require
from ..stage_pages import capture as stages
from ..worker_spans import capture as spans

HERE = Path(__file__).parent
ARMS = ("stage", "shared")


def pins():
    lines = [s.split() for s in (HERE / "hashes").read_text().splitlines()]
    hashes = {k: v for v, k in lines}
    require(len(set(hashes.values())) == len(lines) == 6 and all(
        len(d) == 64 and bytes.fromhex(d).hex() == d for d in hashes.values()), "binary pins")
    require(earlier().items() <= hashes.items() and
            hashes.keys() == earlier().keys() | {"shared", "shared_hold"}, "staged references")
    return hashes


def capture(root, dest, reverse):
    with patch.object(stages, "ARMS", ARMS), patch.object(stages, "pins", pins):
        return spans.capture(root, dest, reverse)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture(args.root.resolve(), args.dest, args.reverse))
