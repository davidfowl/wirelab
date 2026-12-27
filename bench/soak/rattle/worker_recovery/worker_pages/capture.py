"""Keep the two listener policies, reversed cold order and all worker checks."""
import argparse
import json
from pathlib import Path
from unittest.mock import patch

from ..activation.capture import held
from ..process_pages import capture as pages
from ..report import require
from ..resident_entry.capture import ARMS
from ..room.eight.refund.parked.capture import pins


def capture(shipping, handoff, hold, launcher, folder, reverse):
    folder.mkdir()
    binaries = dict(shipping=shipping, handoff=handoff, hold=hold)
    hashes = {k: pins("Rattle", app)[0] for k, app in binaries.items()}
    require(len(set(hashes.values())) == 3, "distinct native executables")
    # The blocking handler exists only here. Start a fresh process for each trial.
    leaders = [held(hold, workers) for workers in (1, 64)]
    with (folder / "leaders.jsonl").open("x") as log:
        print(json.dumps(dict(hashes=hashes, leaders=leaders, reverse=reverse)), file=log)
    failed = 0
    with patch.object(pages, "ARMS", ARMS):
        for mode in pages.MODES[::-1] if reverse else pages.MODES:
            status = pages.compare([shipping, handoff], launcher.resolve(), mode, folder, reverse)
            print(mode, "exit", status, flush=True)
            failed |= status
    require(hashes == {k: pins("Rattle", app)[0] for k, app in binaries.items()}, "changed builds")
    return failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in (*ARMS, "hold", "launcher", "folder"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture(**vars(args)))
