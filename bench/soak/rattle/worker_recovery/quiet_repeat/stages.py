"""Compare the same one-pass guarded rule with two staging thresholds."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..shared_idle import capture as cold

ARMS = ("both", "early")


def capture(previous, candidate, folder, reverse):
    with patch.object(cold, "ARMS", ARMS):
        return cold.capture([previous, candidate], folder, reverse)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("both", type=Path)
    parser.add_argument("early", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture(args.both, args.early, args.folder, args.reverse))
