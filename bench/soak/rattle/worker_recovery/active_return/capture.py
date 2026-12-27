"""Require a separate blocking handler control before the cold comparison."""
import argparse
import json
from pathlib import Path
from unittest.mock import patch

from ..activation.capture import held
from ..report import require
from ..room.eight.refund.parked.capture import pins
from ..shared_idle import capture as cold

ARMS = ("both", "hot")


def capture(both, hot, hold, folder, reverse):
    binaries = dict(both=both, hot=hot, hold=hold)
    hashes = {name: pins("Rattle", path)[0] for name, path in binaries.items()}
    require(len(set(hashes.values())) == 3, "distinct builds required")
    leaders = [held(hold, n) for n in (1, 64)]
    with folder.with_suffix(".jsonl").open("x") as log:
        print(json.dumps(dict(hashes=hashes, leaders=leaders, reverse=reverse)), file=log)
    with patch.object(cold, "ARMS", ARMS):
        status = cold.capture([both, hot], folder, reverse)
    require(hashes == {name: pins("Rattle", path)[0] for name, path in binaries.items()}, "changed build")
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (*ARMS, "hold", "folder"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture(args.both, args.hot, args.hold, args.folder, args.reverse))
