"""Check the measured libraries against the two server controls and replay all CPU gates."""
import json
from pathlib import Path
import subprocess
import sys

from bench.csharp.early_tier import report as timing
from bench.scale.kestrel.dated.report import require
from .control import HERE, replay


def load(folder=HERE):
    rows = list(map(json.loads, (folder / "trials.jsonl").read_text().splitlines()))
    replay(folder / "control.jsonl", timing.validate(rows))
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
    report(load(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE))
