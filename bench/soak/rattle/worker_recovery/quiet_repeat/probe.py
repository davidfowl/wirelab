"""Three framing plans, including the old, early and intermediate boundaries."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..shared_idle.replay import records
from ..report import require
from ..shared_stage import probe as old

LOCAL = 16384
EARLY = 262144
STEPS = tuple(sorted({*old.STEPS, LOCAL, LOCAL + 1, EARLY, EARLY + 1}))


def offers(spans, kind):
    old.offers(spans, kind)
    for width, head, size, cursor, offer, _ in spans:
        if offer != width and (kind == "chunk" or size > old.SMALL):
            if cursor <= head + EARLY:
                require(cursor + offer <= head + EARLY, "intermediate direct crossing")


def verify(path, candidate):
    with patch.object(old, "STEPS", STEPS):
        return _verify(path, candidate)


def _verify(path, candidate):
    # Use the existing offer checks at both external boundaries and
    # enforce the additional internal boundary on the candidate.
    if candidate:
        with patch.object(old, "LOCAL", LOCAL):
            for row, plan in zip(records(path), old.plans(), strict=True):
                spans = old.replay.projection(8192, row["reads"], plan)
                offers(list(spans), plan[0][0])
            return old.verify(path, "shared")
    return old.verify(path, "shared")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    args = parser.parse_args()
    with patch.object(old, "STEPS", STEPS):
        old.capture(args.app)
