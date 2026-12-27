"""Cross-check the actual stock updates and reuse all prior CPU window checks."""
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys

from bench.csharp.early_tier import report as timing
from bench.scale.kestrel.dated.report import require
from .build import ARMS, HERE
from .capture import CLIENT, COUNT, HOST, OPEN, ORDER, WINDOWS


def load(folder=HERE):
    def rows(name):
        return list(map(json.loads, (folder / name).read_text().splitlines()))

    return rows("control.jsonl"), rows("trials.jsonl")


def update(cost, elapsed, served):
    delta = elapsed // served - cost
    return cost + (delta // 16 if delta >= 0 else -(-delta // 16))


def verify(samples):
    require(0 < len(samples) <= 1024, "expected mixed batches")
    args, expected = [], []
    for row in samples:
        prior, served, prefix, end, short, full = row
        require(all(type(x) is int and 0 <= x < 2**63 for x in row)
                and 1 <= served < 256 and prefix <= end
                and (served == 1 or prefix > 200000), "bad interval")
        require((short, full) == (update(prior, prefix, served), update(prior, end, served)), "bad update")
        args.append(",".join(map(str, row[:4])))
        expected.append(f"{short} {full}")
    return args, expected


def validate(controls, rows):
    # early_tier.validate expects its two arm names. Map the candidate only
    # after checking the actual order, identifiers and labels on every row.
    normalized = []
    ids = rows[0]["ids"]
    require(set(ids) == {*ARMS, *HOST}, "wrong manifest")
    for arm, row in zip(ORDER, rows, strict=True):
        require(row["arm"] == arm and row["ids"] == ids, "changed order or identity")
        keys = dict(ids)
        keys["early"] = keys.pop("prefix")
        normalized.append(dict(row, arm="early" if arm == "prefix" else arm, ids=keys))
    timing.validate(normalized)
    sequence = [(arm, rt) for arm in ARMS for rt in ("default", "single")]
    for (arm, runtime), record in zip(sequence, controls[:-1], strict=True):
        require(record["arm"] == arm and record["library"] == ids[arm], "wrong callback library")
        d = record["dispatch"]
        require((d["runtime"], d["phase"], d["wait"]) == (runtime, "handler", "sync") and
                d["window_ms"] == 2000 and d["observed_ms"] >= 2000 and
                d["probes"] == d["complete"] == 8 and d["pending"] == 0, "callback")
    obs = controls[-1]
    require(obs["driver"] == CLIENT and all(
        re.fullmatch("[0-9a-f]{64}", obs[k]) and obs[k] not in ids.values()
        for k in ("host", "library")), "observer identity")
    w = obs["window"]
    require(w["requests"] == COUNT and abs(w["dials"] * 100 - COUNT) <= OPEN * 99, "observer work")
    return verify(obs["samples"])


def report(controls, rows):
    args, expected = validate(controls, rows)
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Prefix.lean",
                                      *args], text=True, timeout=90)
    require(output.splitlines() == expected, "Lean update mismatch")
    samples = controls[-1]["samples"]
    print("mixed batches", len(samples), "median excluded ns", median(s[3] - s[2] for s in samples),
          "strict threshold flips", sum(s[4] <= 50000 < s[5] for s in samples))
    total = sum(WINDOWS) + len(WINDOWS) * COUNT
    print("server, matched JIT, client CPU and matched client wait in µs/GET, p99 ms, GET/s, peak PSS KiB")
    for row in rows:
        print(row["index"], row["arm"], "setup ms", round(row["startup_ns"] / 1e6, 3),
              "lifetime µs/GET", round(row["windows"][-1]["lifetime_ns"] / total / 1000, 3))
        for w in row["windows"]:
            ns = (w["server"]["cpu_ns"], w["server"]["groups_ns"].get("jit", 0),
                  w["client"]["cpu_ns"], sum(w["client"]["wait_ns"].values()))
            print(*(round(n / COUNT / 1000, 3) for n in ns), round(w["p99_us"] / 1000, 3),
                  round(COUNT * 1e9 / w["wall_ns"]), max(w["pss_kib"]))
    args, expected = [], []
    for name, (stock, prefix, won) in zip(("first", "later", "lifetime"), timing.compare(rows), strict=True):
        args.append(",".join(map(str, prefix + stock)))
        expected.append(str(won).lower())
        print(name, "paired CPU %", [round(100 * (b / a - 1), 2) for a, b in zip(stock, prefix)], "gate", won)
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", timing.RULE, *args],
                                     text=True, timeout=90)
    require(output.splitlines() == expected, "Lean decision mismatch")


if __name__ == "__main__":
    report(*load(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE))
