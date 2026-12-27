"""Validate complete rotations. Compare the same metric within each round."""
from fractions import Fraction
from hashlib import sha256
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

from .run import CASES, NAMES, SIZES, plan

HERE = Path(__file__).parent
PAIRS = (("wirelab", "original"), ("plain", "original"), ("terminal", "plain"),
         ("wirelab", "terminal"), ("repeat", "terminal"), ("wirelab", "repeat"),
         ("wirelab", "portable"), ("repeat", "portable"), ("portable", "terminal"))


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def check_stats(stats):
    groups = stats["groups_ns"]
    if any(set(stats[k]) != set(groups) for k in ("wait_ns", "slices")):
        raise ValueError("missing scheduler groups")
    if (any(type(n) is not int or n < 0 for k in ("groups_ns", "wait_ns", "slices")
            for n in stats[k].values()) or stats["cpu_ns"] <= 0
            or stats["residual_ns"] + sum(groups.values()) != stats["cpu_ns"]):
        raise ValueError("process clock")


def checked(rows):
    pins, results = {}, {}
    for row, point in zip(rows, plan(), strict=True):
        i, case, label = point
        size, _, warm, count = CASES[case]
        if (row["trial"], row["case"], row["label"]) != point:
            raise ValueError("rotation")
        if (row["warmup"], row["requests"]) != (warm, count):
            raise ValueError("workload")
        lab = label in ("wirelab", "portable", "repeat")
        if (row["watch"] < 2 if label in ("wirelab", "repeat") else row["watch"] != 0):
            raise ValueError("watch selection")
        names = {"Store.dll", "Http11.dll", "portable.json" if label == "portable"
                 else "Store.runtimeconfig.json"} if lab else {"Origin.dll", "Origin.runtimeconfig.json"}
        if set(row["hashes"]) != names | {"client"}:
            raise ValueError("binary set")
        for name, value in row["hashes"].items():
            key = label if name == "Origin.dll" else name
            if not re.fullmatch("[a-f0-9]{64}", value) or pins.setdefault(key, value) != value:
                raise ValueError("binary changed")
        fields = {}
        for name, value in row["headers"]:
            fields.setdefault(name.lower(), []).append(value)
        tag = sha256((bytes(range(256)) * (size // 256 + 1))[:size]).hexdigest().upper()
        if (fields.get("content-length") != [str(size)] or "transfer-encoding" in fields
                or fields.get("etag", []) != (['"' + tag + '"'] if label == "original" else [])):
            raise ValueError("probe headers")
        if (row["wall_ns"] <= 0 or row["dials"] < 0 or len(row["pss_kib"]) < 2
                or min(row["pss_kib"]) <= 0 or not 0 < row["p50_us"] <= row["p99_us"]
                or not math.isfinite(row["p99_us"])):
            raise ValueError("invalid measurement")
        server, client = row["server"], row["client"]
        for stats in server, client:
            check_stats(stats)
        results[case, label, i] = dict(
            cpu=Fraction(server["cpu_ns"], 1000 * count),
            rps=Fraction(count * 10**9, row["wall_ns"]), p99=Fraction(str(row["p99_us"])),
            client=client["cpu_ns"] / (1000 * count),
            client_wait=sum(client["wait_ns"].values()) / (1000 * count),
            server_wait=sum(server["wait_ns"].values()) / (1000 * count),
            tier=server["groups_ns"].get("jit", 0) / (1000 * count),
            pss=row["pss_kib"][-1] / 1024, dials=row["dials"])
    if len({pins[k] for k in ("original", "plain", "terminal")}) != 3:
        raise ValueError("identical Kestrel controls")
    return results


def comparisons(data):
    for case in SIZES:
        for a, b in PAIRS:
            for key in ("cpu", "rps", "p99"):
                ratios = [data[case, a, i][key] / data[case, b, i][key] for i in range(1, 7)]
                ratio = median(ratios)
                grade = "lower" if 10 * ratio <= 9 else "higher" if 10 * ratio >= 11 else "tie"
                yield case, a, b, key, ratio, grade, sum(x < 1 for x in ratios), min(ratios), max(ratios)


def report(data):
    print("case label server_us GET/s p99_us client_us client_wait_us server_wait_us tier_us end_MiB dials")
    for case in SIZES:
        for label in NAMES:
            group = [data[case, label, i] for i in range(1, 7)]
            print(case, label, *(round(float(median(x[key] for x in group)), 2) for key in group[0]))
    print("case numerator denominator metric ratio grade lower_rounds min max")
    for case, a, b, key, ratio, grade, lower, low, high in comparisons(data):
        print(case, a, b, key, round(float(ratio), 4), grade, lower,
              round(float(low), 3), round(float(high), 3))


if __name__ == "__main__":
    report(checked(read(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "trials.jsonl")))
