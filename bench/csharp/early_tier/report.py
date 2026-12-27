"""Replay matched launches. Use all process CPU, including both warmups."""
import json
from pathlib import Path
import re
import subprocess
import sys

from bench.csharp.stack_pair.report import RULE
from bench.scale.kestrel.dated.report import gates, positive, require
from .build import HERE, ARMS
from .control import TARGETS
from .run import CLIENT, COUNT, HOST, OPEN, ORDER, WINDOWS


def load(folder=HERE):
    def read(file):
        return list(map(json.loads, (folder / file).read_text().splitlines()))

    return read("control.jsonl"), read("trials.jsonl")


def validate(rows):
    ids = rows[0]["ids"]
    require(set(ids) == {*HOST, *ARMS} and ids["stock"] != ids["early"] and
            all(re.fullmatch("[0-9a-f]{64}", v) for v in ids.values()), "identity")
    seen = set()
    for index, (row, arm) in enumerate(zip(rows, ORDER, strict=True)):
        require((row["index"], row["arm"]) == (index, arm), "order")
        require(row["ids"] == ids and row["client"] == CLIENT, "changed binary")
        prior = row["startup_ns"]
        require(positive(prior), "startup")
        for window, warm in zip(row["windows"], WINDOWS, strict=True):
            require(window["requests"] == COUNT and window["warm"] == warm and window["watch"] >= 2, "window")
            require(abs(window["dials"] * 100 - COUNT) <= OPEN * 99, "replacement count")
            require(0 < window["p50_us"] <= window["p99_us"] <= window["wall_ns"] / 1000, "latency")
            require(len(window["pss_kib"]) >= 2 and all(map(positive, window["pss_kib"])), "PSS")
            for name in ("server", "client"):
                clock = window[name]
                require(positive(clock["cpu_ns"]) and positive(clock["matched"]) and
                        sum(clock["groups_ns"].values()) + clock["residual_ns"] == clock["cpu_ns"], name)
                for group in ("groups_ns", "wait_ns", "slices"):
                    require(all(type(v) is int and v >= 0 for v in clock[group].values()), group)
            ns = window["server"]["cpu_ns"]
            require(window["lifetime_ns"] > prior + ns, "CPU outside measured window")
            prior = window["lifetime_ns"]
            key = ns, window["client"]["cpu_ns"], window["wall_ns"]
            require(key not in seen, "duplicate observation")
            seen.add(key)
    return ids


def controls(rows, ids):
    for arm, row in zip(ARMS, rows, strict=True):
        require(row["arm"] == arm and row["library"] == ids[arm], "probe identity")
        hold = row["dispatch"]
        require((hold["runtime"], hold["phase"], hold["wait"]) == ("single", "handler", "sync") and
                hold["window_ms"] == 2000 and hold["observed_ms"] >= 2000 and
                hold["probes"] == hold["complete"] == 8 and hold["pending"] == 0, "callback")
        for target in TARGETS:
            heading = next((line for line in row["listings"] if target in line), "")
            wanted = "FullOpts" if arm == "early" and target != "ReadSide:Try(" else "Tier0"
            require(heading.startswith("; Assembly listing for method ") and heading.endswith(wanted + ")"),
                    "first tier " + target)


def compare(rows):
    for i in range(len(WINDOWS) + 1):
        def cpu(r):
            if i == len(WINDOWS):
                return r["windows"][-1]["lifetime_ns"]
            return r["windows"][i]["server"]["cpu_ns"]

        stock = [cpu(rows[0]), cpu(rows[3])]
        early = [cpu(rows[1]), cpu(rows[2])]
        yield stock, early, gates(early, stock)


def report(probes, rows):
    controls(probes, validate(rows))
    total = sum(WINDOWS) + COUNT * len(WINDOWS)
    print("Each window: server, matched JIT, client, client wait (µs/GET), GET/s, p99 ms, PSS KiB")
    for r in rows:
        print(r["index"], r["arm"], "setup ms", round(r["startup_ns"] / 1e6, 2),
              "lifetime µs/GET", round(r["windows"][-1]["lifetime_ns"] / total / 1000, 2))
        for w in r["windows"]:
            ns = [w["server"]["cpu_ns"], w["server"]["groups_ns"].get("jit", 0),
                  w["client"]["cpu_ns"], sum(w["client"]["wait_ns"].values())]
            pss = w["pss_kib"]
            print([round(v / COUNT / 1000, 2) for v in ns], round(COUNT * 1e9 / w["wall_ns"]),
                  round(w["p99_us"] / 1000, 2), pss[0], max(pss), pss[-1])
    args, expected = [], []
    for name, (stock, early, won) in zip(("first", "later", "lifetime"), compare(rows), strict=True):
        args.append(",".join(map(str, early + stock)))
        expected.append(str(won).lower())
        print(name, "paired CPU %", [round(100 * (b / a - 1), 2) for a, b in zip(stock, early)], "gate", won)
    actual = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", RULE, *args], text=True, timeout=90)
    require(actual.splitlines() == expected, "Lean decisions")


if __name__ == "__main__":
    report(*load(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE))
