"""Require the full rotated comparison and report client and server separately."""
import argparse
import json
from pathlib import Path
import re

from ..cold.replay import check_listener, compare
from ..watch.replay import joint
from .capture import FILES, order


def checked(rows):
    hashes = None
    seen = set()
    for point, row in zip(order(), rows, strict=True):
        if tuple(row["point"]) != point or any(type(x) is not type(y) for x, y in zip(row["point"], point)):
            raise ValueError("wrong launch order")
        pos, reader, mode, count, trial = point
        if (row["jit"] is not (mode == "jit") or row["serverGC"] is not True
                or row["runtime"] != "11.0.1" or row["prep"] is not None):
            raise ValueError("unexpected runtime or warmup")
        if hashes is None:
            hashes = row["hashes"]
            if (set(hashes) != set(FILES) or len(set(hashes.values())) != len(FILES)
                    or not all(re.fullmatch("[a-f0-9]{64}", v) for v in hashes.values())):
                raise ValueError("invalid build identities")
        if row["hashes"] != hashes:
            raise ValueError("build changed")
        t = row["target"]
        check_listener(t, count)
        stamps = tuple(sorted(t.items()))
        if stamps in seen:
            raise ValueError("duplicate process")
        seen.add(stamps)
        m = {k: row[k] for k in ("client", "cpu", "allocated", "rss", "peak")}
        if any(type(v) is not int or v <= 0 for v in m.values()) or m["rss"] > m["peak"]:
            raise ValueError("process totals")
        cpu, wait, bracket = row["reader"]
        if (any(type(v) is not int or v < 0 for v in row["reader"])
                or not 0 < bracket <= t["sent"] - t["armed"]):
            raise ValueError("reader interval")
        m.update(offer=t["offer"], total=t["reply"], wait=t["reply"] - t["send"],
                 front=t["front"] - t["start"], last=t["last"] - t["start"],
                 reply=t["reply"] - t["start"], drained=t["joined"],
                 read_cpu=cpu, runnable=wait, bracket=bracket, excess=max(0, cpu + wait - bracket))
        # These are the existing comparison's role names. Neither host warms up.
        yield (pos, reader, "prepare" if mode == "aot" else "direct", count, trial), m


def report(rows):
    samples = list(checked(rows))
    print("queue reader metric unit jit_median p95 aot_median p95 lower higher unclear")
    for count in (1, 128):
        for reader in ("overlap", "separate"):
            group = [(p, m) for p, m in samples if p[1] == reader and p[3] == count]
            for metric in group[0][1]:
                base, candidate, result = compare(group, count, reader, metric)
                unit, divisor = ("KiB", 1024) if metric in ("allocated", "rss", "peak") else ("ms", 10**6)
                print(count, reader, metric, unit, *(round(v / divisor, 3) for v in base + candidate), *result)
            print(count, reader, "joint improvements", sum(joint(group)))
    print("reader accounting over bracket", sum(bool(m["excess"]) for _, m in samples))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=Path(__file__).with_name("cold.jsonl"))
    with parser.parse_args().path.open() as stream:
        report(map(json.loads, stream))
