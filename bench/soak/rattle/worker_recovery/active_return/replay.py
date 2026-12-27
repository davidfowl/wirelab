"""Check barrier, timer, credit and cold observations against the native builds."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..parked_collect.check import grants
from ..process_pages import quiet
from ..report import require
from ..shared_idle import replay as cold
from .capture import ARMS
from . import timers

HERE = Path(__file__).parent
PINS = dict(both=cold.PINS["both"],
            hot="31ed8744a68ad6c08ac7c657bd1c7844655cb8ded79df5f21b4502db6d6e2be8",
            hold="14c28e996205a923863dec72d92e6ad234f3f5166ff4fe728aa20384794a7ecb")


def barrier(row, reverse, pins):
    require(row["reverse"] is reverse, "barrier order")
    hashes = row["hashes"]
    require(hashes == pins and set(hashes) == {*ARMS, "hold"} and len(set(hashes.values())) == 3
            and all(len(v) == 64 and bytes.fromhex(v).hex() == v for v in hashes.values()), "barrier digests")
    for leaders, n in zip(row["leaders"], (1, 64), strict=True):
        require(len(leaders) == 2 and all(type(i) is int and 0 <= i < n for i in leaders), "leaders")


def trials(order, pins, reverse):
    with patch.object(cold, "ARMS", ARMS):
        results = cold.trials(*order, {k: pins[k] for k in ARMS}, reverse)
    cuts = iter(order[2])
    for result in results:
        scans = [next(cuts)["tasks"] for _ in range(cold.PLAN[result["work"]][1])]
        # Count which tasks read bytes since the previous snapshot and
        # which had never done so before. Include probes as in cold_get.
        first = [result["readers"]]
        repeated = [0]
        for old, new in zip(scans[:-1], scans[1:], strict=True):
            first.append(sum(a[0] == 0 < b[0] for a, b in zip(old, new, strict=True)))
            repeated.append(sum(0 < a[0] < b[0] for a, b in zip(old, new, strict=True)))
        result.update(first_reads=first, returning=repeated)
    return results


def verify(folder):
    results = []
    orders = []
    for reverse, name in enumerate(("first", "review")):
        meta, = cold.records(folder / f"{name}.jsonl")
        if not reverse:
            pins = PINS if folder.resolve() == HERE.resolve() else meta["hashes"]
        barrier(meta, bool(reverse), pins)
        orders.append(cold.load(folder / name))
        results.append(trials(orders[-1], pins, reverse))
    row, = cold.records(folder / "timers.jsonl")
    timers.check(row, pins["hold"])
    grants(folder, {"hot": pins["hot"]})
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
