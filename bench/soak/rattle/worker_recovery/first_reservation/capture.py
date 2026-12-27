"""Three verified executables, each with the same guarded idle return."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..fixed_stage.capture import pins as earlier
from ..report import require
from ..stage_pages import capture as stages
from ..worker_spans import capture as spans

HERE = Path(__file__).parent
ARMS = ("guarded", "initial", "stage")


def pins():
    lines = [line.split() for line in (HERE / "hashes").read_text().splitlines()]
    hashes = {key: value for value, key in lines}
    require(len(lines) == len(set(hashes.values())) == 6 and all(
        len(v) == 64 and bytes.fromhex(v).hex() == v for v in hashes.values()), "distinct binaries")
    require(hashes.keys() == {"initial", "initial_hold"} | earlier().keys() and
            earlier().items() <= hashes.items(), "changed reference binary")
    return hashes


def capture(root, dest, reverse):
    name = "review" if reverse else "first"
    cold = stages.paired.pages.cold
    with (dest / f"{name}-regions.jsonl").open("x") as stream:
        scan = spans.Scan(stream)
        with (patch.object(cold, "measure", scan.measure), patch.object(spans.bands, "observe", scan.observe),
              patch.object(stages, "pins", pins), patch.object(stages, "ARMS", ARMS)):
            status = spans.prior.capture(root, dest, reverse)
        require(scan.pending is None and scan.count == 36, "region coverage")
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture(args.root.resolve(), args.dest, args.reverse))
