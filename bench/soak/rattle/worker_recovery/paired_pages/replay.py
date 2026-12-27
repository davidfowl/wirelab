"""Recompute each start before pairing measurements across listener policies."""
import argparse
from pathlib import Path
import subprocess
from unittest.mock import patch

from ..active_return import replay as gate
from ..report import require
from ..resident_entry import replay as entry
from ..worker_pages import replay as previous
from .capture import ARMS, PINS, pages

HERE = Path(__file__).parent
load = gate.cold.load
records = gate.cold.records


def failed(row):
    return bool(row["misses"] or row["over"])


def block(order, flags, mode, reverse):
    with patch.object(entry, "ARMS", ARMS), patch.object(previous, "ARMS", ARMS):
        rows = previous.trials(order, flags, mode, reverse, PINS, PINS["launch"])
    samples = iter(order[1])
    for row in rows:
        window = [next(samples) for _ in row["quiet_series"]]
        # Linux schedstat covers just the driving thread inside the
        # observer. Never add the concurrent sampler to its wall time.
        for sample in window:
            # burst.observer starts the rollup clock at zero. Its
            # successive intervals sum to span, even if RSS peaked first.
            require(sample["span_ns"] <= sample["samples"] * sample["gap_ns"],
                    "impossible sampler coverage")
            require(min(sample["rss_ns"], sample["rollup_ns"]) > 0, "missing peak time")
            require(sample["driver_ns"] + sample["queued_ns"] <= sample["active_ns"],
                    "driver outside active interval")
            require(sample["driver_ns"] + sample["observer_cpu_ns"] <= sample["client_cpu_ns"],
                    "missing client CPU")
        row["server_ns"] = sum(s["server_cpu_ns"] for s in window)
        row["client_ns"] = sum(s["client_cpu_ns"] for s in window)
        row["observer_ns"] = sum(s["observer_cpu_ns"] for s in window)
        row["gap_ns"] = max(s["gap_ns"] for s in window)
        require(all(0 <= h <= q for h, q in zip(row["huge"], row["quiet_series"], strict=True)),
                "huge outside quiet reading")
        require(bool(row["needed"]) == any(10*v > 11*row["first"] for v in row["quiet_series"][1:]),
                "growth verdict")
    return rows


def outcomes(series, reverse, statuses, blocks):
    modes = pages.MODES[::-1] if reverse else pages.MODES
    for mode, log in zip(modes, statuses, strict=True):
        expected = int(any(map(failed, blocks[mode])))
        require(log == dict(mode=mode, reverse=reverse, status=expected), "capture verdict or order")
    return [dict(series=series, **row) for mode in modes for row in blocks[mode]]


def pair(rows):
    # Always use the *same* period index. Picking the highest reading
    # separately on each side could compare different upload counts.
    by_key = {}
    for row in rows:
        key = row["series"], row["work"], row["build"]
        group = by_key.setdefault(key, {})
        require(row["mode"] not in group, "duplicate")
        group[row["mode"]] = row
    for key, group in by_key.items():
        require(group.keys() == set(pages.MODES), "unpaired")
        baseline, control = (group[m] for m in pages.MODES)
        require(baseline["start"] == control["start"], "unmatched start")
        if key[1] != "mixed":
            require(baseline["served"] == control["served"], "different work")
        q, h, c = baseline["quiet_series"], baseline["huge"], control["quiet_series"]
        for i, (b, k, y) in enumerate(zip(q[1:], h[1:], c[1:], strict=True), 1):
            yield (*key, i), (q[0], b, h[0], k, c[0], y)


def balance(point):
    a, b, h, k, x, y = point
    initial = 10*b - 11*a
    predicted = initial - (10*k - 11*h)
    actual = 10*y - 11*x
    return initial, predicted, actual - predicted, actual


def project(rows):
    points = dict(pair(rows))
    command = ["lean", "-DwarningAsError=true", "--run", HERE / "Balance.lean"]
    args = [",".join(map(str, point)) for point in points.values()]
    output = subprocess.check_output([*command, *args], text=True, timeout=90)
    verdicts = {p: balance(v) for p, v in points.items()}
    require([tuple(map(int, line.split())) for line in output.splitlines()] == list(verdicts.values()),
            "Lean two-endpoint arithmetic")
    return verdicts


def verify(folder):
    orders, results = [], []
    for reverse, name in ((False, "first"), (True, "review")):
        path = folder / name
        blocks = {}
        for mode in pages.MODES[::-1] if reverse else pages.MODES:
            order = load(path / mode)
            flags = records(path / f"{mode}.jsonl")
            blocks[mode] = block(order, flags, mode, reverse)
            orders.append(order)
        results.extend(outcomes(name, reverse, records(path / "order.jsonl"), blocks))
    gate.cold.prove(orders)
    gate.quiet.prove(orders)
    return results, project(results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    rows, pairs = verify(parser.parse_args().folder)
    for key, values in pairs.items():
        print("BALANCE", *key, *values)
    print(*rows[0])
    for row in rows:
        print(*row.values())
    misses = sum(map(failed, rows))
    print(misses, "of", len(rows), "starts missed")
    raise SystemExit(int(misses > 0))
