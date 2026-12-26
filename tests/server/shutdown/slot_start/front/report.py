"""Check every recorded cycle before comparing process medians and tails."""
import argparse
import json
import math
from pathlib import Path
from statistics import median

from .run import PLANS, order

COLUMNS = "setup pool publish published first front write written reply last returned joined".split()


def cycle(arm, queued, stamps):
    t = dict(zip(COLUMNS, stamps, strict=True))
    missing = {"pool", "publish", "published"} if arm == "stock" else set()
    if {name for name in t if t[name] is None} != missing:
        raise ValueError("incorrect publication marks")
    if any(type(x) is not int or x < 0 for x in stamps if x is not None):
        raise ValueError("invalid clock")

    def require(names):
        values = [t[k] for k in names.split()]
        if sorted(values) != values:
            raise ValueError(f"out of order: {names}")

    require("setup returned joined")
    require("setup first front write written joined")
    require("write reply joined")
    require("front last joined")
    if queued == 1 and t["first"] != t["last"]:
        raise ValueError("more than one handler")
    if arm != "stock":
        require("setup pool publish published returned")
        # Publication can run concurrently with request processing.
        require("publish first")
    return t


def checked(rows, plan):
    expected = ((i, arm, observer, q) for i, (arm, observer) in enumerate(order(PLANS[plan]))
                for q in (1, 128))
    for row, point in zip(rows, expected, strict=True):
        if (tuple(row[k] for k in ("run", "arm", "observer", "queued")) != point
                or row["columns"] != COLUMNS or row["slots"] != 128 or row["warmups"] != 5
                or row["cycles"] != 25 or len(row["samples"]) != 25):
            raise ValueError("wrong comparison group")
        if not all(math.isfinite(row[k]) and row[k] > 0 for k in ("processAllocatedBytes", "processCpuMs")):
            raise ValueError("invalid process totals")
        yield row, [cycle(row["arm"], row["queued"], s) for s in row["samples"]]


def report(rows, plan):
    groups = list(checked(rows, plan))
    clients = sum(t["reply"] < t["written"] for _, times in groups for t in times)
    early = sum(t["first"] < t["published"] for row, times in groups if row["arm"] != "stock" for t in times)
    print("client before write continuation", clients, "| handler before publication returned", early)
    print("run arm reader queued | median us to setup, pool, publish, published, first, front, write, written, reply,"
          " last | median paired reply minus written | p95 reply, last | CPU ms/cycle, bytes/cycle")
    for row, times in groups:
        def us(key, tail=False):
            if times[0][key] is None:
                return "-"
            values = sorted(t[key] for t in times)
            value = values[math.ceil(.95 * len(times)) - 1] if tail else median(values)
            return round(value / 1000, 1)

        print(row["run"], row["arm"], row["observer"], row["queued"],
              *(us(k) for k in COLUMNS[:10]),
              round(median(t["reply"] - t["written"] for t in times) / 1000, 1),
              us("reply", True), us("last", True),
              round(row["processCpuMs"] / len(times), 3), round(row["processAllocatedBytes"] / len(times)))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("plan", choices=PLANS)
    cli.add_argument("file", type=Path, nargs="?")
    args = cli.parse_args()
    source = args.file or Path(__file__).with_name(args.plan + ".jsonl")
    report(map(json.loads, source.read_text().splitlines()), args.plan)
