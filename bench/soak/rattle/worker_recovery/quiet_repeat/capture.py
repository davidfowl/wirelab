"""Repeat only the mixed pairs with the existing native listeners."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..return_credit import capture as original

MIXED = {"mixed": original.cold.PLAN["mixed"]}


def capture(ordinary, diagnostic, folder, reverse):
    folder.mkdir()
    rc = 0
    with patch.object(original.cold, "PLAN", MIXED):
        for mode in original.MODES[::-1] if reverse else original.MODES:
            rc |= original.compare(ordinary, diagnostic, mode, folder, reverse)
    return rc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ordinary", type=Path)
    parser.add_argument("diagnostic", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture(args.ordinary, args.diagnostic, args.folder, args.reverse))
