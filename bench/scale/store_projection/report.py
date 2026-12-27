"""Replay the store controls and all five shuffled rounds before reporting CPU."""
import gzip
import json
import math
from pathlib import Path
import re
from statistics import median
import subprocess
import sys

from ..copy_path.report import configs, require, scheduler
from ..kestrel.dated.report import gates
from .run import ENGINES, LOADS, MODES, NGINX, plan

HERE = Path(__file__).parent


def read(path):
    with gzip.open(path, "rt") if path.suffix == ".gz" else path.open() as f:
        return list(map(json.loads, f))


def lean(path, args=()):
    return subprocess.check_output(["lean", "-DwarningAsError=true", "--run", path, *args],
                                   text=True, timeout=60).splitlines()


def controls(lines):
    actual = [line for line in lines if re.match(r"^\w+ (GET|HEAD) [0-9 ]+$", line)]
    require(actual == lean(HERE / "Selection.lean"), "field selection or successor control")


def check(rows):
    expected = configs()["on"]
    pins = rows[0]["hashes"]
    require(set(pins) == {"nginx", "normal", "wide", *MODES, "Http11.dll", "Store.runtimeconfig.json"}
            and all(re.fullmatch("[a-f0-9]{64}", v) for v in pins.values())
            and len(set(pins.values())) == len(pins) and pins["nginx"] == NGINX, "binary identities")
    arguments = []
    for position, row in zip(plan(), rows, strict=True):
        trial, kind, repeat, mode = position
        require(type(row["trial"]) is int and type(row["repeat"]) is int and
                position == (row["trial"], row["kind"], row["repeat"], row["mode"]), "launch order")
        require(row["hashes"] == pins, "binary changed")
        dotnet = mode != "nginx"
        require(row["config"] == (None if dotnet else expected), "configuration mismatch")
        require(type(row["watch"]) is int and (row["watch"] >= 2 if dotnet else row["watch"] == 0),
                "watch threads")
        _, connections, warm, n = LOADS[kind]
        require(connections == 4 and row["requests"] == n and row["warmup"] == warm, "workload")
        require(type(row["dials"]) is int and row["dials"] >= 0, "redials")
        arguments.append(f"{100 if dotnet else 1000},{n},{row['dials']}")
        require("calls" not in row and type(row["wall_ns"]) is int and row["wall_ns"] > 0, "timing")
        require(0 < row["p50_us"] <= row["p99_us"] and math.isfinite(row["p99_us"]), "latency")
        require(len(row["pss_kib"]) >= 2 and all(type(v) is int and v > 0 for v in row["pss_kib"]),
                "PSS samples")
        scheduler(row["server"])
        scheduler(row["client"])
    require(lean(HERE.parent / "copy_path/Replacement.lean", arguments) == ["true"] * len(arguments),
            "quota-only redial bounds")


def wins(group, candidate, control):
    def cpu(trial, mode):
        return [row["server"]["cpu_ns"] for row in group
                if row["trial"] == trial and row["mode"] == mode]

    return [trial for trial in range(1, 6) if gates(cpu(trial, candidate), cpu(trial, control))]


def summary(rows):
    print("mode server_us wait_us client_us wait_us p50 p99 GET/s dials start peak end")
    for kind in LOADS:
        group = [r for r in rows if r["kind"] == kind]
        print(kind)
        for mode in ENGINES:
            runs = [r for r in group if r["mode"] == mode]

            def mid(key):
                return round(median(key(r) for r in runs), 2)

            def clocks(who):
                return (mid(lambda r: r[who]["cpu_ns"] / r["requests"] / 1000),
                        mid(lambda r: sum(r[who]["wait_ns"].values()) / r["requests"] / 1000))

            print(mode, *clocks("server"), *clocks("client"), mid(lambda r: r["p50_us"]),
                  mid(lambda r: r["p99_us"]), mid(lambda r: r["requests"] * 1e9 / r["wall_ns"]),
                  mid(lambda r: r["dials"]), mid(lambda r: r["pss_kib"][0]),
                  mid(lambda r: max(r["pss_kib"])), mid(lambda r: r["pss_kib"][-1]))
        for a, b in (("project", "stock"), ("nginx", "project"), ("nginx", "stock")):
            print(a, "lower than", b, wins(group, a, b), "reverse", wins(group, b, a))


if __name__ == "__main__":
    controls((HERE / "controls.txt").read_text().splitlines())
    records = read(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "trials.jsonl.gz")
    check(records)
    summary(records)
