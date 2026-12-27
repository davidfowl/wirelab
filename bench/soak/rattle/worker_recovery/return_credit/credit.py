"""Replay the held fixed/chunked grant schedule against one diagnostic mode."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..room.eight.refund.parked import capture as credit
from .capture import MODES


def check(app, mode):
    original = credit.child

    def launch(command, port, **kwargs):
        return original([*command, mode], port, **kwargs)

    with patch.object(credit, "child", launch):
        credit.capture("Rattle", app, False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("mode", choices=MODES)
    args = parser.parse_args()
    check(args.app, args.mode)
