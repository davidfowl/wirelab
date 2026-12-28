"""Apply the unchanged offer and visit checks to the local-pop build."""
from argparse import ArgumentParser
import json
from pathlib import Path
from unittest.mock import patch

from . import receipts, relay_marks

PIN = "e293f91f221a6e6998c04dd118242a3ee29d699fe12714884deebee1e67eea97"


def replay(row):
    with patch.object(receipts, "PIN", PIN):
        return receipts.replay(row)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    if args.capture:
        with patch.object(relay_marks, "PIN", PIN):
            relay_marks.capture(args.path, args.capture.resolve())
    raise SystemExit(replay(json.loads(args.path.read_text())))
