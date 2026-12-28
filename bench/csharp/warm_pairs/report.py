"""Replay matched warmup trials. Never combine different revisions into one ratio."""
import argparse
import csv
import json
from math import isfinite
from pathlib import Path
import re
from statistics import median

from .capture import COUNT, ENGINES, INPUTS, OPEN, WARMUPS, schedule

HERE = Path(__file__).resolve().parent
METRICS = ("rps", "cpu_us_per_request", "p50_us", "p99_us", "end_kib", "new_connections")


def metrics(row):
    values = {key: float(row[key]) for key in METRICS}
    if (int(row["requests"]) != COUNT
            or any(not isfinite(x) or x <= 0 for k, x in values.items() if k != "new_connections")
            or not 0 <= int(row["new_connections"]) <= COUNT
            or values["p50_us"] > values["p99_us"]):
        raise ValueError("invalid exchange count, metric or percentile")
    return values


def replay(rows):
    result = {}
    pins = None
    for row, key in zip(rows, schedule(), strict=True):
        if ((row["pair"], row["server"], row["warm"]) != key
                or row["sockets"] != OPEN or row["senders"] != 4):
            raise ValueError("unexpected trial order or workload")
        if pins is None:
            pins = row["digests"]
            if (set(pins) != {p.name for p in INPUTS}
                    or not all(re.fullmatch("[0-9a-f]{64}", v) for v in pins.values())):
                raise ValueError("missing or malformed file hash")
        if row["digests"] != pins:
            raise ValueError("build changed between trials")
        if any(type(row[k]) is not int for k in ("requests", "new_connections", "idle_kib", "end_kib", "rps")):
            raise ValueError("expected integer count")
        if row["idle_kib"] <= 0:
            raise ValueError("invalid starting PSS")
        result[key] = metrics(row)
    return result


def archive(revision):
    result = {}
    path = HERE.parents[1] / "scale" / f"main-{revision}.csv"
    with path.open() as src:
        for row in csv.DictReader(src):
            if row["run"] != "warm" or row["case"] != "1000 open" or row["server"] not in ENGINES:
                continue
            key = int(row["trial"]), row["server"]
            if key in result or int(row["connections"]) != OPEN or int(row["body_bytes"]) != 3:
                raise ValueError("unexpected published series")
            result[key] = metrics(row)
    if set(result) != {(i, engine) for i in range(1, 6) for engine in ENGINES}:
        raise ValueError("missing published pair")
    return result


def compare(title, a, b):
    print(title)
    for field in METRICS:
        x, y = ([row[field] for row in rows] for rows in (a, b))
        detail = ""
        if field != "new_connections":
            ratios = [100 * (p / q - 1) for p, q in zip(x, y, strict=True)]
            detail = (f" paired {median(ratios):+.1f}% [{min(ratios):+.1f}, {max(ratios):+.1f}]"
                      f" first lower {sum(v < 0 for v in ratios)}/{len(ratios)}")
        print(f"  {field} {median(x):g} / {median(y):g}{detail}")


def report(path):
    with path.open() as src:
        series = replay(map(json.loads, src))
    print(f"{len(series) * COUNT:,} timed replies")
    groups = {(name, warm): [series[i, name, warm] for i in range(6)]
              for name in ENGINES for warm in WARMUPS}
    for warm in WARMUPS:
        compare(f"Blood / C# at {warm}", *(groups[name, warm] for name in ENGINES))
    for name in ENGINES:
        compare(f"{name} 500k / 200k", *(groups[name, warm] for warm in reversed(WARMUPS)))
    for revision in ("bd5c8d55", "e5ca4181", "33f09d0b"):
        rows = archive(revision)
        compare(f"Archived {revision} Blood / C#", *([rows[i, name] for i in range(1, 6)] for name in ENGINES))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("path", nargs="?", type=Path, default=HERE / "timing.jsonl")
    report(cli.parse_args().path)
