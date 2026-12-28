"""Match the lone-head decisions to native visits and retain all timing failures."""
from argparse import ArgumentParser
import gzip
import json
from pathlib import Path
import subprocess

from . import lone_capture, look_turn, service
from .. import dispatch, split
from ..gates import require


def decisions(row):
    projection, vectors, expected = [], [], []
    for line in row["marks"]:
        if not line.startswith("visit "):
            projection.append(line)
            continue
        columns = line.split()
        require(len(columns) == 22, "decision fields")
        projection.append(" ".join(columns[:14]))
        _, turn, cost, status, _, _, number, count = map(int, columns[1:9])
        *args, free = map(int, columns[14:])
        if not turn:
            require(not any([*args, free]), "choice without a pop")
            continue
        require(min(args) >= 0 and (not count or number == args[2]), "prior requests")
        vectors.append(",".join(map(str, (*args, cost, free))))
        expected.append({0: "none", 1: "send", 2: "send", 3: "send", 4: "skip"}[status])
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                      look_turn.HERE / "LoneHead.lean", *vectors], timeout=60, text=True)
    require(result.splitlines() == expected, "decision differs from Lean")
    # Code 4 denotes an omitted offer. The tagged send/receive format is unchanged.
    return look_turn.analyze(dict(row, marks=projection), pending=True)


def replay(path, reverse=False):
    require(split.idle_slots.LIMIT * 10**9 == dispatch.LIMIT == 10**9, "deadline changed")
    failed = False
    with gzip.open(path, "rt") as stream:
        for line, (n, arm) in zip(stream, service.order(reverse), strict=True):
            row = json.loads(line)
            require("failure" not in row and (row["name"], row["arm"], row["sha256"]) ==
                    (n, arm, lone_capture.PINS[arm]), "case or binary")
            require(min(row[k] for k in ("server_cpu_ms", "client_cpu_ms", "peak_kib")) > 0, "cost")
            p = dispatch.path(row["trace"])
            require(p["elapsed"] == round(row["waiter_ms"] * split.MS)
                    and row["passed"] is (p["elapsed"] < dispatch.LIMIT), "deadline")
            failed |= not row["passed"]
            print(n, arm, *(round(row[k], 3) for k in
                  ("waiter_ms", "server_cpu_ms", "client_cpu_ms", "peak_kib")),
                  "first, excess sleep, reply, tail ms", *(round(x / split.MS, 3) for x in
                  (p["elapsed"] - p["tail"], p["excess"], p["reply"], p["tail"])))
            if arm == "plain":
                require(not row["marks"], "unexpected marks")
                continue
            counts, overall, _, visits = decisions(row)
            require(not overall["full"] and not overall["closed"], "failed offer")
            sums = service.budgets(visits, row["trace"])
            require(sums[0] == p["elapsed"] - p["tail"] and sums[-1] >= p["floor"], "budget")
            print("1-39", dict(counts), "other", dict(overall - counts))
            print("earliest ms", *(round(x / split.MS, 3) for x in sums))
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--reverse", action="store_true")
    raise SystemExit(replay(**vars(parser.parse_args())))
