"""Compare instrumented and ordinary clients against the same stock library."""
import argparse
import json
from pathlib import Path
from statistics import median

from .report import load, REQUESTS, summarize


def validate(control, ordinary):
    delay, parts = control["delay_ns"], control["sample"]
    if (delay != 10_000_000 or len(parts) != 5 or any(type(t) is not int or t < 0 for t in parts)
            or sum(parts[1:]) != parts[0] or min(parts[-2:]) < delay):
        raise ValueError("missing delayed reader or delayed completion")
    if len(ordinary) != 8:
        raise ValueError("expected eight ordinary stock processes")
    for trial, row in enumerate(ordinary, 1):
        if (row["trial"] != trial or row["requests"] != REQUESTS
                or any(type(v) is not int or v <= 0 for v in row.values())
                or row["p50_ns"] > row["p99_ns"] or row["p99_ns"] > row["wall_ns"]
                or min(row["allocated_bytes"], row["cpu_ns"], row["peak_kib"]) <= 0):
            raise ValueError("invalid ordinary trial")


def compare(folder):
    control = json.loads((folder / "control.json").read_text())["control"]
    ordinary = list(map(json.loads, (folder / "ordinary.jsonl").read_text().splitlines()))
    validate(control, ordinary)
    groups = load(folder)
    pairs = [(row, pair[0]) for row, (_, pair) in zip(ordinary, groups["aa"], strict=True)]
    print("Instrumented versus ordinary stock", summarize(pairs, REQUESTS))
    for label, trials in groups.items():
        for rows in zip(*(pair for _, pair in trials)):
            rate = median(REQUESTS * 1e9 / r["wall_ns"] for r in rows)
            after = median(100 * sum(s[-1] + s[-2] for s in r["tail"]) /
                           sum(s[1] for s in r["tail"]) for r in rows)
            print(f"{label} {rows[0]['arm']} {rate:,.0f} GET/s, {after:.2f}% after arrival")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    compare(parser.parse_args().folder)
