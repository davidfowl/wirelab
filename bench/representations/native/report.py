"""Validate all Rattle timing captures before reporting paired changes."""
import argparse
import csv
from math import isfinite
from pathlib import Path
import re
from statistics import median

from bench.representations.classification import run as classification
from bench.representations.fragments import run as fragments
from bench.representations.lifetime import report as lifetime
from bench.representations.storage.report import CASES as STORAGE

# Connections per process, with 64 exchanges per connection.
CAPTURES = {
    "storage/serial": (STORAGE, 64),
    "storage/mixed": (("mixed",), 128),
    "classification/serial": (classification.SERIAL, 64),
    "classification/split": (classification.SPLIT, 64),
    "classification/pipeline": (classification.BATCH, 128),
    "fragments/serial": (fragments.SERIAL, 64),
    "fragments/pipeline": (fragments.BATCH, 128),
    "lifetime/serial": (lifetime.CASES["native"], 64),
}
PAIRS = (("before", "after"), ("after", "before")) * 3
METRICS = ("cpu_ns", "rss_kib", "private_dirty_kib", "p99_us")
COLUMNS = "engine case build n cpu_ns warm_kib rss_kib private_dirty_kib p50_us p99_us signature".split()


def samples(path, experiment, engine, signatures, smoke=False):
    cases, rounds = CAPTURES[experiment]
    count = (8 if smoke else rounds) * 64
    study = experiment.split("/")[0]
    control = study == "lifetime"
    orders = lifetime.ORDERS if control else PAIRS
    prefix = ["round", "order"] if control else ["pair"]
    groups = {case: [{} for _ in orders] for case in cases}
    with path.open(newline="") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != prefix + COLUMNS:
            raise ValueError(f"{path} unexpected columns")
        for row in reader:
            where = f"{path} line {reader.line_num}"
            case = row["case"]
            if None in row or None in row.values() or row["engine"] != engine or case not in groups:
                raise ValueError(f"{where} unexpected sample")
            index = int(row[prefix[0]])
            if not 0 <= index < len(orders) or int(row["n"]) != count:
                raise ValueError(f"{where} wrong round or exchange count")
            group = groups[case][index]
            position = len(group)
            if (position >= len(orders[index]) or row["build"] != orders[index][position]
                    or (control and int(row["order"]) != position)):
                raise ValueError(f"{where} duplicate or out-of-order build")
            sig = row["signature"]
            if not re.fullmatch("[0-9a-f]{16}", sig) or signatures.setdefault((study, case), sig) != sig:
                raise ValueError(f"{where} response signature mismatch")
            costs = [float(row[key]) for key in (*METRICS, "p50_us", "warm_kib")]
            if not all(isfinite(x) and x > 0 for x in costs) or float(row["p50_us"]) > float(row["p99_us"]):
                raise ValueError(f"{where} invalid cost or latency")
            group[row["build"]] = row
    for case, groups_by_round in groups.items():
        for i, group in enumerate(groups_by_round):
            if tuple(group) != orders[i]:
                raise ValueError(f"{path} incomplete {case} round {i}")
    return groups


def paired(rows, key):
    before = [float(r["before"][key]) for r in rows]
    after = [float(r["after"][key]) for r in rows]
    changes = [100 * (b / a - 1) for a, b in zip(before, after)]
    return median(before), median(after), median(changes), None, sum(d < 0 for d in changes)


def report(root, *, compat=False, smoke=False):
    if smoke and not compat:
        raise ValueError("--smoke requires --compat")
    engine = "rust" if compat else "native"
    signatures = {}
    data = {name: samples(root / (name + ".csv"), name, engine, signatures, smoke)
            for name in CAPTURES}
    label = "rustc compatibility" if compat else "Native Rattle"
    print(label + (" (smoke)" if smoke else ""))
    for name, groups in data.items():
        effect = lifetime.effect if name == "lifetime/serial" else paired
        for case, rows in groups.items():
            parts = [name, case]
            for key in METRICS:
                base, trial, change, gap, wins = effect(rows, key)
                noise = "" if gap is None else f", gap {gap:.1f}%"
                parts.append(f"{key} {base:.1f}→{trial:.1f} ({change:+.1f}%, {wins}/6{noise})")
            print(*parts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--compat", action="store_true", help="require rustc compatibility rows")
    parser.add_argument("--smoke", action="store_true", help="only for eight connections per compatibility process")
    args = parser.parse_args()
    if args.smoke and not args.compat:
        parser.error("--smoke requires --compat")
    report(args.output, compat=args.compat, smoke=args.smoke)
