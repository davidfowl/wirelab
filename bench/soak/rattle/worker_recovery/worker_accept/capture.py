"""Three cold listeners, paired capacity controls and one inherited page policy."""
import argparse
import json
from pathlib import Path
from unittest.mock import patch

from ..activation.capture import held
from ..process_pages import capture as pages
from ..report import require
from ..room.eight.refund.parked.capture import pins

GATES = ("port", "narrow")
ARMS = ("shipping", *GATES)
APPS = (*ARMS, "port_hold", "narrow_hold", "transfer")


def identities(folder):
    hashes = {key: pins("Rattle", folder / key)[0] for key in APPS}
    require(len(set(hashes.values())) == len(APPS), "distinct native adapters")
    return hashes


def capture(folder, output, reverse):
    hashes = identities(folder)
    output.mkdir()
    with (output / "leaders.jsonl").open("x") as log:
        for arm in GATES[::-1] if reverse else GATES:
            # Two waves on the same connections. No barrier in timed builds.
            leaders = [held(folder / f"{arm}_hold", n) for n in (1, 64)]
            print(json.dumps(dict(arm=arm, hashes=hashes, leaders=leaders, reverse=reverse)),
                  file=log, flush=True)
    with patch.object(pages, "ARMS", ARMS):
        status = pages.compare([folder / k for k in ARMS], (folder / "launch").resolve(),
                               "inherit", output, reverse)
    require(hashes == identities(folder), "changed executables")
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="binaries and launch")
    parser.add_argument("output", type=Path, help="new destination")
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture(args.folder.resolve(), args.output, args.reverse))
