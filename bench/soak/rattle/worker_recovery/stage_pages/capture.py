"""Run §657 binaries through the two §637 listener policies and keep the §650 observations."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..fixed_stage.capture import ARMS, pins, previous
from ..paired_pages import capture as paired

HERE = Path(__file__).parent


def capture(root, dest, reverse):
    hashes = pins()
    previous.identify(root, hashes)
    with (patch.object(paired, "PINS", hashes), patch.object(paired, "ARMS", ARMS),
          (dest.parent / (dest.name + "-bands.jsonl")).open("x") as log,
          patch.object(paired.pages.cold, "roster", previous.measure(log))):
        rc = paired.capture(root, dest, reverse)
    previous.identify(root, hashes)
    return rc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture(args.root.resolve(), args.dest, args.reverse))
