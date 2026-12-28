"""Pair each .NET drain build with two launches of the same original binary."""
from itertools import permutations
import json
from pathlib import Path
from statistics import mean, median

from .measure import PEERS, late


def values(row):
    first, *groups = row["groups"]
    if row["peers"] != PEERS or first["size"] != 0 or tuple(g["size"] for g in groups) != tuple(late.sizes(row["batch"])):
        raise ValueError("wrong workload")
    if any(g["outcomes"] != {"complete": late.COUNT} or g["cpu_ns"] <= 0 for g in row["groups"]):
        raise ValueError("incomplete exchange")
    before, after = row["pss_kib"]
    cpu = [g["cpu_ns"] / (late.COUNT * 1000) for g in sorted(groups, key=lambda g: g["size"])]
    return [before / 1024, after / 1024, row["release_cpu_ns"] / (1000 * PEERS), *cpu, mean(cpu)]


def report(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    names = ("stock", "deferred", "repeat")
    if len(rows) != 18:
        raise ValueError("expected all six orders")
    for i, order in enumerate(permutations(names)):
        batch = rows[i * 3:i * 3 + 3]
        if [(r["batch"], r["variant"]) for r in batch] != [(i + 1, arm) for arm in order]:
            raise ValueError("unmatched batch")
    hashes = [{r["library"] for r in rows if r["variant"] == name} for name in names]
    if any(len(h) != 1 for h in hashes) or hashes[0] != hashes[2] or hashes[0] == hashes[1]:
        raise ValueError("binary mismatch")
    samples = [[values(r) for r in rows if r["variant"] == name] for name in names]
    print(path.name, "stock, deferred, repeat, median paired %, aggregate %, lower than both")
    for i, name in enumerate(("FIN MiB", "one byte, MiB", "release", *late.SIZES, "mixed")):
        x, y, z = [[sample[i] for sample in arm] for arm in samples]
        pairs = [100 * (2 * b / (a + c) - 1) for a, b, c in zip(x, y, z, strict=True)]
        print(name, *(round(v, 2) for v in (median(x), median(y), median(z), median(pairs),
                                          100 * (mean(y) / mean(x + z) - 1))),
              sum(b < min(a, c) for a, b, c in zip(x, y, z, strict=True)))


if __name__ == "__main__":
    for filename in ("deferred.jsonl", "burst.jsonl"):
        report(Path(__file__).with_name(filename))
