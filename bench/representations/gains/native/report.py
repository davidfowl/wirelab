"""Check the exact gains driver schedule before comparing the two readers."""
import argparse
import csv
from hashlib import sha256
from math import isfinite
from pathlib import Path
from statistics import median

from ..control import CASES_TO_TIME
from ..run import CASES
from bench.representations.once.report import report

HERE = Path(__file__).resolve().parent
ALL = (*CASES, "mixed", "pipeline", "split")
CURRENT = ("small", "wide", "one", "large", "mixed")
TRIALS = (("all", ALL, 4096, False), ("current", CURRENT, 8192, False),
          ("identical", CASES_TO_TIME, 4096, True), ("interleaved", CASES_TO_TIME, 4096, True))
METRICS = ("cpu_ns", "warm_kib", "rss_kib", "private_dirty_kib", "p50_us", "p99_us")


def schedule(cases, interleave):
    for pair in range(6):
        i = pair % len(cases)
        order = cases[i:] + cases[:i]
        versions = ("after", "before") if pair % 2 else ("before", "after")
        if interleave:
            for case in order:
                for build in versions:
                    yield pair, case, build
        else:
            for build in versions:
                for case in order:
                    yield pair, case, build


def read(path, engine, cases, n, interleave, signatures):
    samples = {}
    with path.open() as stream:
        reader = csv.DictReader(stream)
        expected = ["pair", "engine", "case", "build", "n", *METRICS, "signature"]
        if reader.fieldnames != expected:
            raise ValueError(f"{path}: unexpected columns")
        for row, key in zip(reader, schedule(cases, interleave), strict=True):
            if (None in row or (int(row["pair"]), row["case"], row["build"]) != key
                    or row["engine"] != engine or int(row["n"]) != n):
                raise ValueError(f"{path}: unexpected sample for {key}")
            values = {m: float(row[m]) for m in METRICS}
            if (not all(isfinite(v) and v > 0 for v in values.values())
                    or values["p50_us"] > values["p99_us"]):
                raise ValueError(f"{path}: invalid metrics for {key}")
            signature = row["signature"]
            if not signature or signatures.setdefault(key[1], signature) != signature:
                raise ValueError(f"{path}: reply mismatch for {key}")
            samples[key] = values
    return samples


def reference():
    # Compare reply signatures only. The archive uses a different compiler.
    signatures = {}
    read(HERE.parent / "rust.csv", "rust", ALL, 4096, False, signatures)
    return signatures


def changes(rows, case, metric):
    return [100 * (rows[i, case, "after"][metric] / rows[i, case, "before"][metric] - 1)
            for i in range(6)]


def check_captures(root):
    expected = []
    for name, *_ in TRIALS:
        file = name + ".csv"
        expected.append(f"{sha256((root / file).read_bytes()).hexdigest()}  {file}")
    if (root / "captures.sha256").read_text().splitlines() != expected:
        raise ValueError("capture digest or order differs from the driver output")


def validate(root):
    check_captures(root)
    signatures = reference()
    trials = {}
    for name, cases, n, interleave in TRIALS:
        path = root / (name + ".csv")
        trials[name] = read(path, "native", cases, n, interleave, signatures)
        report(path, ["native"], cases, n)
    for case in CASES_TO_TIME:
        for metric in ("cpu_ns", "rss_kib", "private_dirty_kib", "p99_us"):
            gap = median(map(abs, changes(trials["identical"], case, metric)))
            delta = median(changes(trials["interleaved"], case, metric))
            print(case, metric, f"identical absolute gap {gap:.1f}% paired change {delta:+.1f}%")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=HERE)
    if not __debug__:
        parser.error("enable assertions")
    validate(parser.parse_args().root.resolve())
