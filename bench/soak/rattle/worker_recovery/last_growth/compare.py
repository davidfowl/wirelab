"""Run the unchanged finite overlap workload with balanced order."""
import argparse
from pathlib import Path

from .. import pairs

HERE = Path(__file__).parent
ARMS = ("ordinary", "capped")
PINS = {
    "ordinary": "b060e33415ee313d0180aa8ce8c884b88f60be50e14522beaa20e53d2c144a8d",
    "capped": "e76bc33bf419e0ca95070b7983a2dcb19a8490d15c95f1a973a7a5ce88448bd2",
}


def plan():
    return pairs.plan(ARMS)


def capture(folder, binaries):
    return pairs.capture(folder, binaries, ARMS)


def verify(folder):
    expected = PINS if folder.resolve() == (HERE / "runs").resolve() else None
    return pairs.verify(folder, ARMS, expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE / "runs")
    parser.add_argument("--capture", nargs=2, type=Path, metavar=("ORDINARY", "CAPPED"))
    args = parser.parse_args()
    status = 0
    if args.capture:
        status = capture(args.folder, dict(zip(ARMS, args.capture, strict=True)))
    for row in verify(args.folder):
        print(*(f"{k}={v}" for k, v in row.items()))
    raise SystemExit(status)
