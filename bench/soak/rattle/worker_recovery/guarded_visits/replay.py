"""Check native socket offers, grant controls and cold observations on matching builds."""
import argparse
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from ..process_pages import quiet
from ..report import require
from ..shared_idle import replay as cold
from ..shared_stage import probe as stage
from ..visit import measure, probe, replay as visit

HERE = Path(__file__).parent
PINS = dict(eight=cold.PINS["both"],
            four="c5911d00a19a12bbe11c6628674a98c2c589a0150bf7502af28d6eb2285e8962")


def reader(width, rows, cases):
    spans = []
    counts = Counter()
    for record, case in zip(rows, cases, strict=True):
        actual = list(visit.projection(width, [record], [case]))
        stage.offers(actual, case[0])
        counts[case[0]] += len(actual)
        spans.extend(actual)
    return spans, counts


def sockets(folder):
    cases = probe.exchanges()
    pins = {}
    all_spans = []
    for arm, width in probe.ARMS.items():
        pins[arm], rows = visit.records(folder, arm)
        spans, counts = reader(width, rows, cases)
        direct = sum(offer != width for _, _, _, _, offer, _ in spans)
        require(direct > 0, "no distinct direct offer")
        print(arm, len(rows), "pairs", dict(counts), len(spans), "reads", direct, "distinct")
        all_spans.extend(spans)
    print("Lean bytes and distinct offers", visit.lean(all_spans))
    return pins


def trials(order, pins, reverse):
    with patch.object(cold, "ARMS", tuple(probe.ARMS)):
        return cold.trials(*order, pins, reverse)


def verify(folder):
    pins = sockets(folder)
    if folder.resolve() == HERE.resolve():
        require(pins == PINS, "archive digests")
    measure.verify_credit(folder, pins)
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
