"""Replay short mixed pairs under the exact original gates."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..return_credit import replay as prior
from .capture import MIXED

HERE = Path(__file__).parent
cold = prior.cold


def pair(block, records, mode, reverse):
    pins = {"ordinary": cold.PINS["ordinary"], mode: prior.DIAGNOSTIC}
    with patch.object(cold, "ARMS", tuple(pins)), patch.object(cold, "PLAN", MIXED):
        results = cold.trials(*block, pins, reverse)
    workers = list(prior.snapshots(records, block[2], mode))
    return results, workers


def replay(folder, reverse):
    orders, snapshots, pairs = [], [], []
    for mode in prior.MODES[::-1] if reverse else prior.MODES:
        block = cold.load(folder / mode)
        results, workers = pair(block, cold.records(folder / f"{mode}.jsonl"), mode, reverse)
        orders.append(block)
        snapshots.extend(workers)
        pairs.extend(results)
    cold.prove(orders)
    prior.prove(snapshots)
    return pairs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE / "reverse")
    parser.add_argument("--forward", action="store_true")
    args = parser.parse_args()
    rows = replay(args.folder, not args.forward)
    for row in rows:
        print(row["build"], row["first"], row["later"], "peak", row["high"],
              "driver misses", row["misses"], "over", row["over"])
    raise SystemExit(int(any(row["misses"] or row["over"] for row in rows)))
