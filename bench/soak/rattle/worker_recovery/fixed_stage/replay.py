"""Replay all §650 checks with the new pair and test actual fixed read offers."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..guarded_residency import replay as previous
from . import controls
from .capture import ARMS, HERE, pins


def verify(root):
    # Keep the original checks for both schedules and the full band roster.
    with (patch.object(previous, "ARMS", ARMS), patch.object(previous, "pins", pins),
          patch.object(previous, "controls", controls)):
        return previous.verify(root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    rows = verify(parser.parse_args().folder)
    print(*rows[0])
    for row in rows:
        print(*row.values())
    misses = sum(map(previous.prior.failed, rows))
    print(misses, "of", len(rows), "starts missed")
    raise SystemExit(int(misses > 0))
