"""Compare quiet mapping totals with the independent idle and worker records."""
import argparse
import csv
from itertools import groupby
from pathlib import Path
import subprocess

from .....report import read, require
from ...compare import plan, SIZES
from ..replay import replay as workers, snapshots
from . import idle
from .capture import DIGEST, HEADER
from .observe import KEYS, validate

HERE = Path(__file__).parent
GROUPS = {"nh", "hg", "ordinary", "stack", "other"}


def batches(path, header):
    with path.open() as stream:
        rows = csv.reader(stream)
        require(next(rows, None) == header, "mapping columns")
        width = 1 if header == idle.HEADER else 3
        for _, batch in groupby(rows, key=lambda row: row[:width]):
            stamp = None
            groups = {}
            for row in batch:
                require(len(row) == len(header), "mapping field count")
                prefix, name = row[:header.index("group")], row[header.index("group")]
                require(stamp is None or stamp == prefix, "mixed readings")
                stamp = prefix
                require(name in GROUPS and name not in groups, "mapping group")
                n, *values = map(int, row[len(prefix) + 1:])
                t = dict(zip(KEYS, values, strict=True))
                require(n > 0, "empty mapping group")
                validate(t)
                groups[name] = t
            require({"stack", "other"} <= groups.keys(), "missing named group")
            yield stamp, groups


def baseline(path):
    for (stamp, groups), (trial, count) in zip(batches(path, idle.HEADER),
                                               enumerate(idle.ORDER), strict=True):
        index, workers, threads, sockets, duration = map(int, stamp)
        require((index, workers, threads, sockets) == (trial, count, count + 3, 2)
                and duration > 0, "idle listener")
        yield count, groups.get("nh", {}).get("Size", 0), groups.get("nh", {}).get("Rss", 0)


def check_model(cases):
    output = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", HERE / "Footprint.lean",
         *(f"{base},{observed},{seen}" for base, observed, seen in cases)], text=True, timeout=90)
    values = [int(line.split()[1]) for line in output.splitlines() if line.startswith("residual ")]
    require(values == [observed - base - 2052 * seen for base, observed, seen in cases],
            "Lean footprint mismatch")
    return values


def reconcile(folder, results, base):
    traffic = {label: list(read(folder / label, "uploads.csv")) for label in SIZES}
    replies = {(label, start, p): times[2] for (label, start, p, kind), times, _
               in snapshots(folder / "workers.csv") if kind == "probe"}
    data = batches(folder / "maps.csv", HEADER)
    cases, rows = [], []
    previous = 0
    for label, start in plan():
        result = results[label, start]
        for p, period in enumerate(result["periods"]):
            stamp, groups = next(data, (None, None))
            require(stamp and stamp[:3] == [label, str(start), str(p)], "mapping order")
            quiet, begin, end = map(int, stamp[3:])
            require(quiet == period["quiet"], "wrong quiet reading")
            connect = min(r["connect"] for r in traffic[label] if (r["start"], r["period"]) == (start, p))
            require(previous < connect and replies[label, start, p] <= begin < end, "mapping clock")
            previous = end
            nh = groups.get("nh", {})
            cases.append((base, nh.get("Size", 0), period["seen"]))
            rows.append(dict(work=label, start=start, period=p, build=result["build"],
                             seen=period["seen"], quiet=quiet, groups=groups, duration=end - begin,
                             gap=quiet - sum(t["Rss"] for t in groups.values())))
    require(next(data, None) is None, "extra mapping sample")
    for row, value in zip(rows, check_model(cases), strict=True):
        row["residual"] = value
    return rows


def replay(folder):
    ladder = list(baseline(folder / "idle.csv"))
    # Fix the first idle 64-worker reading as the predictor. Show both.
    base = next(size for count, size, _ in ladder if count == 64)
    results = workers(folder, DIGEST)
    return ladder, results, reconcile(folder, results, base)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    ladder, results, rows = replay(args.folder)
    print("idle workers, nh virtual and resident KiB", ladder)
    print("misses", sum(r["misses"] for r in results.values()))
    print("body start release period seen quiet gap residual | group virtual resident (KiB)")
    for row in rows:
        print(*(row[k] for k in ("work", "start", "build", "period", "seen", "quiet", "gap", "residual")),
              *((k, t["Size"], t["Rss"]) for k, t in row["groups"].items()))
