"""Validate every measured combination before reporting matched round deltas."""
import csv
from math import isfinite
from pathlib import Path
from statistics import median
import sys

from bench.representations.borrowing.component import COUNT
from bench.representations.borrowing.run import CASES, ORDERS
from .meter import CASES as METER_CASES
from .run import BUILDS, ROUNDS


def read(path):
    with path.open() as source:
        return list(csv.DictReader(source))


def contrast(a, b):
    """Median of within-round percent changes and count of cheaper rounds."""
    changes = [100 * (y / x - 1) for x, y in zip(a, b, strict=True)]
    return median(changes), sum(x < 0 for x in changes)


def summarize(mode, name, metric, values):
    before, classified, helper, both = values
    pairs = [(before, classified), (before, helper), (before, both),
             (classified, both), (helper, both)]
    levels = " ".join(f"{median(v):.1f}" for v in values)
    effects = " ".join(f"{change:+.1f}%({wins})" for change, wins in
                       (contrast(x, y) for x, y in pairs))
    print(mode, name, metric, levels, effects)


def timing(root, mode):
    rows = read(root / (mode + ".csv"))
    head = mode == "heads"
    cases = COUNT if head else CASES[mode]
    assert len(rows) == len(cases) * 8 * 4
    for name in cases:
        group = [r for r in rows if r["case"] == name]
        assert len(group) == 32
        expected = COUNT[name] if head else ROUNDS[mode] * 64
        table = {(int(r["round"]), int(r["order"])): r for r in group}
        for i in range(8):
            for j, index in enumerate(ORDERS[i % 4]):
                row = table[i, j]
                assert row["build"] == BUILDS[index] and int(row["n"]) == expected
        if not head:
            assert group[0]["signature"] and len({r["signature"] for r in group}) == 1
            assert all(float(r["p99_us"]) >= float(r["p50_us"]) > 0 and int(r["warm_kib"]) > 0
                       for r in group)
        metrics = ("total_cpu_ns",) if head else ("cpu_ns", "rss_kib", "private_dirty_kib", "p99_us")
        for key in metrics:
            scale = expected if head else 1
            values = [[float(table[i, ORDERS[i % 4].index(j)][key]) / scale
                       for i in range(8)] for j in range(4)]
            assert all(isfinite(x) and x > 0 for v in values for x in v)
            summarize(mode, name, "ns/head" if head else key, values)


def storage(root):
    rows = read(root / "meter.csv")
    assert len(rows) == len(METER_CASES) * 2 * 4
    data = {(r["case"], int(r["close"]), r["build"]): r for r in rows}
    for name in METER_CASES:
        for close in (0, 1):
            batch = [data[name, close, build] for build in BUILDS]
            assert batch[0]["signature"] and len({r["signature"] for r in batch}) == 1
            assert all(int(r["n"]) == (2 if close else 126) for r in batch)
            before, classified, helper, both = batch
            for a, b in ((before, classified), (helper, both)):
                assert all(a[key] == b[key] for key in a if key != "build")
            assert int(before["copied_bytes"]) - int(before["field_bytes"]) == int(both["copied_bytes"])
            assert int(both["field_bytes"]) == 0 and int(both["pushes"]) == 1
            if not close:
                print(name, "field bytes removed", before["field_bytes"], "capacity added",
                      before["cap_bytes_added"], "to", both["cap_bytes_added"])


def report(root):
    storage(root)
    print("Median levels: before classified helper both")
    print("Paired changes (wins of 8): classified/before helper/before both/before both/classified both/helper")
    for mode in ("heads", *ROUNDS):
        timing(root, mode)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent)
