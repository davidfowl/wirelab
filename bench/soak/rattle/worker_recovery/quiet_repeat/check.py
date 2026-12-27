"""Replay both reservation thresholds, including measured reads, grants and deadlines."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..parked_collect.check import grants
from ..process_pages import quiet
from ..report import require
from ..shared_idle import replay as cold
from . import probe
from .stages import ARMS

HERE = Path(__file__).parent
PINS = dict(both=cold.PINS["both"],
            early="224931a35b4004ffcaf5be66564a65a3eaa24dabfc11a665c47c21dd6b339d84")


def trials(order, pins, reverse):
    with patch.object(cold, "ARMS", ARMS):
        return cold.trials(*order, pins, reverse)


def verify(folder):
    pins = {arm: probe.verify(folder / f"{arm}.jsonl", arm == "early") for arm in ARMS}
    if folder.resolve() == HERE.resolve():
        require(pins == PINS, "archive digests")
    grants(folder, pins)
    orders = [cold.load(folder / name) for name in ("first", "review")]
    results = [trials(order, pins, reverse) for reverse, order in enumerate(orders)]
    cold.prove(orders)
    quiet.prove(orders)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    results = verify(parser.parse_args().folder)
    failures = 0
    for rows in results:
        print(*rows[0])
        for result in rows:
            print(*result.values())
            failures += bool(result["misses"] or result["over"])
    print("Replay complete.", failures, "of", sum(map(len, results)), "starts missed")
    raise SystemExit(int(failures > 0))
