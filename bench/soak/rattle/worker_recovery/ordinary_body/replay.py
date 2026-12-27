"""Replay the two orders with the earlier driver, credit, clock and peak checks."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..equal_mix import replay as equal
from . import controls
from .capture import ARMS, COLD, HERE, cohort, pins

prior = equal.prior
gate = prior.gate


def block(path, name, reverse, hashes):
    order = prior.load(path / "inherit")
    flags = prior.records(path / "inherit.jsonl")
    if name == "equal":
        with patch.object(equal, "ARMS", ARMS), patch.object(equal, "PINS", hashes):
            return order, equal.block(order, flags, reverse)
    if name != "cold":
        raise ValueError("unknown plan")
    with patch.object(prior, "ARMS", COLD), patch.object(prior, "PINS", hashes):
        return order, prior.block(order, flags, "inherit", reverse)


def verify(root):
    hashes = pins()
    controls.check(root / "controls", hashes)
    results = []
    orders = []
    fixed = gate.quiet.active
    for reverse, series in ((False, "first"), (True, "review")):
        path = root / series
        row, = prior.records(path / "leaders.jsonl")
        with patch.object(gate, "ARMS", ("shipping", "ordinary")):
            gate.barrier(row, reverse, cohort(hashes))
        for plan in ("equal", "cold"):
            order, rows = block(path / plan, plan, reverse, hashes)
            orders.append(order)
            results.extend(dict(series=series, **r) for r in rows)

    def active(work):
        return equal.active(work) if work == "equal" else fixed(work)

    gate.cold.prove(orders)
    with patch.object(gate.quiet, "active", active):
        gate.quiet.prove(orders)
        equal.bounded(point for _, _, cuts in orders for point in gate.quiet.points(cuts))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    rows = verify(parser.parse_args().folder)
    print(*rows[0])
    for row in rows:
        print(*row.values())
    misses = sum(map(prior.failed, rows))
    print(misses, "of", len(rows), "starts missed")
    raise SystemExit(int(misses > 0))
