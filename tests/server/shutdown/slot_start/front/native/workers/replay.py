"""Check the complete startup matrix and replay its decisions against Lean."""
import argparse
import json
from pathlib import Path
import re
from statistics import median
import subprocess

from .capture import order, verify_pool
from ..capture import FILES
from ...cold.replay import check_listener, compare
from ...placement import direction
from ...watch.replay import joint

HERE = Path(__file__).resolve().parent
CLOCKS = ("wait", "total", "last", "from_decision", "last_from_decision")


def checked(rows, reverse=False):
    hashes = None
    seen = set()
    for point, row in zip(order(reverse), rows, strict=True):
        if tuple(row["point"]) != point or any(type(x) is not type(y) for x, y in zip(row["point"], point)):
            raise ValueError("wrong launch order")
        mode, pos, reader, runtime, count, trial = point
        verify_pool(row, mode)
        if (row["jit"] is not (runtime == "jit") or row["serverGC"] is not True
                or row["runtime"] != "11.0.1" or row["prep"] is not None):
            raise ValueError("unexpected runtime or warmup")
        if hashes is None:
            hashes = row["hashes"]
            if (set(hashes) != set(FILES) or len(set(hashes.values())) != len(FILES)
                    or not all(re.fullmatch("[a-f0-9]{64}", v) for v in hashes.values())):
                raise ValueError("invalid build identities")
        if row["hashes"] != hashes:
            raise ValueError("build changed")
        t = row["target"].copy()
        decision = t.pop("decision")
        check_listener(t, count)
        if type(decision) is not int or not t["armed"] <= decision <= t["start"]:
            raise ValueError("wrong decision bracket")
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
        m.update(wait=t["reply"] - t["send"], total=t["reply"], last=t["last"] - t["start"],
                 from_decision=t["reply"] - decision, last_from_decision=t["last"] - decision,
                 front=t["front"] - decision, setup=t["start"] - decision, reply=t["reply"] - t["start"],
                 returnedWorkers=row["returnedWorkers"], drainedWorkers=row["drained"],
                 read_cpu=cpu, runnable=wait, bracket=bracket, excess=max(0, cpu + wait - bracket))
        # Existing cold comparison names its candidate "prepare".
        yield runtime, (pos, reader, "prepare" if mode == "four" else "direct", count, trial), m


def decisions(group, arguments):
    base = list(joint(group))
    wins = 0
    for index, earlier in enumerate(base):
        block = group[index * 15:(index + 1) * 15]
        clear = []
        for key in CLOCKS:
            batches = [(block[j][0][2], median(m[key] for _, m in block[j:j + 5])) for j in (0, 5, 10)]
            x, = [v for arm, v in batches if arm == "prepare"]
            a, b = [v for arm, v in batches if arm == "direct"]
            lower = direction(x, a, b) == "later"
            clear.append(lower)
            arguments.append((f"{x},{a},{b}", str(lower).lower()))
        if earlier != all(clear[:3]):
            raise ValueError("disagreement with fresh-process gate")
        wins += all(clear)
    return sum(base), wins


def report(rows, reverse=False):
    samples = list(checked(rows, reverse))
    arguments = []
    print("runtime queue reader metric unit default_median p95 four_median p95 lower higher unclear")
    for runtime in ("jit", "aot"):
        for count in (1, 128):
            for reader in ("overlap", "separate"):
                group = [(p, m) for r, p, m in samples if r == runtime and p[1] == reader and p[3] == count]
                for metric in group[0][1]:
                    base, candidate, result = compare(group, count, reader, metric)
                    if metric.endswith("Workers"):
                        unit, scale = "threads", 1
                    elif metric in ("allocated", "rss", "peak"):
                        unit, scale = "KiB", 1024
                    else:
                        unit, scale = "ms", 10**6
                    print(runtime, count, reader, metric, unit,
                          *(round(v / scale, 3) for v in base + candidate), *result)
                print(runtime, count, reader, "three/five clock wins", *decisions(group, arguments))
    args, expected = zip(*arguments)
    output = subprocess.check_output(["lean", "--run", HERE.parents[1] / "watch/Launch.lean", *args],
                                     text=True, timeout=90)
    if tuple(output.splitlines()) != expected:
        raise ValueError("Lean decision disagreement")
    print(len(args), "Lean checks, reader accounting over bracket", sum(m["excess"] > 0 for _, _, m in samples))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=HERE / "first.jsonl")
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    with args.path.open() as stream:
        report(map(json.loads, stream), args.reverse)
