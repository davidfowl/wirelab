"""Check the measured libraries against the two server controls and replay all CPU gates."""
import json
from pathlib import Path
import subprocess
import sys

from bench.csharp.early_tier import report as timing
from bench.scale.kestrel.dated.report import require
from .control import ARMS, HERE, replay


def layouts(rows, ids):
    for arm, row in zip(ARMS, rows, strict=True):
        require(row["arm"] == arm and row["library"] == ids[arm], "layout identity")
        method = row["declaration"]
        require(row["layout"] == "runtime" and (method["owner"], method["name"]) == ("Wire", "Session")
                and method["flags"] == (0x2000 if arm == "stock" else 0x2200), "runtime async flags")
        require((row["fills"], row["lines"], row["awaits"]) == (2, 3, 11), "loop counts")
    left, right = rows
    require(left["bytes"] == right["bytes"] == 2793 and left["sha256"] == right["sha256"]
            and left["declaration"]["token"] == right["declaration"]["token"], "session IL")


def load(folder=HERE, name="trials.jsonl"):
    rows = list(map(json.loads, (folder / name).read_text().splitlines()))
    ids = timing.validate(rows)
    replay(folder / "control.jsonl", ids)
    layouts(list(map(json.loads, (folder / "layout.jsonl").read_text().splitlines())), ids)
    return rows


def report(rows):
    count = timing.COUNT
    total = sum(timing.WINDOWS) + len(timing.WINDOWS) * count
    print("server, matched tiered JIT, client, matched client wait in µs/GET, p99 ms, peak PSS KiB")
    for row in rows:
        print(row["arm"], "setup ms", round(row["startup_ns"] / 1e6, 2),
              "lifetime µs/GET", round(row["windows"][-1]["lifetime_ns"] / total / 1000, 2))
        for w in row["windows"]:
            ns = (w["server"]["cpu_ns"], w["server"]["groups_ns"].get("jit", 0),
                  w["client"]["cpu_ns"], sum(w["client"]["wait_ns"].values()))
            print(*(round(n / count / 1000, 2) for n in ns), round(w["p99_us"] / 1000, 2), max(w["pss_kib"]))
    args, expected = [], []
    for name, (stock, early, win) in zip(("first", "later", "lifetime"), timing.compare(rows), strict=True):
        args.append(",".join(map(str, early + stock)))
        expected.append(str(win).lower())
        print(name, "paired CPU %", [round(100 * (b / a - 1), 2) for a, b in zip(stock, early)], "gate", win)
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", timing.RULE, *args],
                                     text=True, timeout=90)
    require(output.splitlines() == expected, "Lean decisions")


if __name__ == "__main__":
    if len(sys.argv) == 2:
        report(load(Path(sys.argv[1])))
    else:
        for name in ("trials.jsonl", "reserved.jsonl"):
            print(name)
            report(load(name=name))
