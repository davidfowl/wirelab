"""Use #370's admission cases and all guarded checks on both native stores."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
from unittest.mock import patch

from bench.scale.rattle_claim_expiry import admission, pins

HELPER = "f817441d457d0d1c3a1e3a3184cbf7e5b5368a82b70384d9801bd19386bac393"
RESERVE = "4b44e6cf3b028ae0a857710c98d12bdd27e5b84da9f00f44ab71b57e9099f5ef"


@contextmanager
def pinned():
    with patch.dict(pins.PINS, helper=HELPER, reserve=RESERVE):
        yield


def replay(lines):
    failed = False
    for text, case in zip(lines, admission.plan(), strict=True):
        name, rooms, waiting, delay = case
        row = json.loads(text)
        pins.require((row["arm"], row["rooms"], row["waiting"], row["delay_ms"]) == case, "trial")
        pins.require(row["sha256"] == pins.PINS[name] and row["slots"] == 512, "build or capacity")
        try:
            # Both carry the #370 guard. Require its expiry and refund marks.
            high = admission.check(dict(row, arm="guard"))
        except (ValueError, KeyError) as error:
            high = str(error)
            failed = True
        last = max((end - begin for begin, _, end in row.get("stamps", [])), default=0)
        print(name, rooms, waiting, delay, round(last / 1e6, 3), row.get("reused"), high)
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--reserve", action="store_true", help="Do not advertise a dual poll as a spare")
    args = parser.parse_args()
    variant = "reserve" if args.reserve else "helper"
    with patch.object(admission, "ARMS", ("guard", variant)), pinned():
        if args.capture:
            pins.require("WIRELAB_HELP_TRACE" not in os.environ, "tracing")
            admission.capture(args.path, args.capture.resolve())
        with args.path.open() as stream:
            raise SystemExit(replay(stream))
