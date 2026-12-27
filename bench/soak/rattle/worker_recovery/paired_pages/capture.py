"""Use the exact post-handover adapters with the listener-only THP control."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch

from ..process_pages import capture as pages
from ..report import require

ARMS = ("port", "narrow")
BASE = Path(__file__).resolve().parent.parent / "worker_accept"
PINS = {key: digest for digest, key in (line.split() for line in
        (BASE / "hashes").read_text().splitlines()) if key in (*ARMS, "launch")}


def identify(root):
    for name in (*ARMS, "launch"):
        path = root / name
        require(sha256(path.read_bytes()).hexdigest() == PINS[name], "wrong " + name)


def capture(root, dest, reverse):
    identify(root)
    dest.mkdir()
    modes = pages.MODES[::-1] if reverse else pages.MODES
    failed = 0
    with patch.object(pages, "ARMS", ARMS), (dest / "order.jsonl").open("x") as log:
        for mode in modes:
            status = pages.compare([root / k for k in ARMS], root / "launch", mode, dest, reverse)
            identify(root)
            print(json.dumps(dict(mode=mode, reverse=reverse, status=status)), file=log, flush=True)
            print(mode, "exit", status, flush=True)
            failed |= status
    return failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture(args.root.resolve(), args.dest, args.reverse))
