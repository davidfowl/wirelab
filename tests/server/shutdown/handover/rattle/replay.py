"""Replay the shared handover checks and the native Rattle extensions."""
import argparse
import json
from math import isfinite
from pathlib import Path
from statistics import median

from ..blood import replay as common
from ..blood.run import EXPIRY_MS, PREPARE_MS, require

CASES = {**common.CASES, "repeat": 1200, "held-expiry": EXPIRY_MS, "tight": PREPARE_MS}
REPEAT_MS = 700


def order(block):
    return reversed(CASES) if block % 2 else iter(CASES)


def check(row, case):
    require(set(row["rss_kib"]) == ({"n"} if case == "invalid" else {"o", "n"}), "missing RSS")
    if case in common.CASES:
        common.check(row, case)
        return
    limit = CASES[case]
    require(row["case"] == case and row["preparation_ms"] == limit, "changed schedule")
    require(all(n > 0 for n in row["rss_kib"].values()) and row["children_cpu_ms"] > 0, "missing cost")
    t, clients = row["ms_from_signal"], row["clients"]
    require(t["signal"] == 0 and all(isfinite(x) and x >= 0 for x in t.values()), "invalid clock")

    events = ["signal", "prepared"]
    replacement = ["permit", "reply_3", "replacement_done"]
    if case == "tight":
        events += ["permit", "reply_5", "replacement_done", "resume", "reply_1", "reply_3", "draining", "closed"]
        require(t["o_exit"] < limit, "old process waited out preparation")
        expected, calls = {"1": "o", "3": "o", "5": "n", "partial": "eof"}, 2
    elif case == "repeat":
        events += ["repeat", "first_ready", "draining", "closed", "o_exit", *replacement]
        # Earlier than even the earliest renewed deadline.
        require(REPEAT_MS <= t["repeat"] < limit - 1, "missed second prepare")
        require(limit - 1 <= t["first_ready"] <= t["draining"] <= limit + 500, "renewed deadline")
        expected, calls = {"1": "eof", "3": "n"}, 0
    else:
        events += ["draining", *replacement, "release", "reply_1"]
        require(limit - 1 <= t["draining"] <= limit + 1000, "expiry")
        expected, calls = {"1": "o", "3": "n"}, 1
    if case != "repeat":
        events.append("o_exit")
    events.append("n_exit")
    require(set(events) == t.keys() and [t[key] for key in events] == sorted(t.values()), "event order")
    for key in expected:
        if expected[key] == "eof" and clients.get(key) == "reset":
            expected[key] = "reset"
    require(clients == expected, "wrong generation or client outcome")
    require(row["handlers"] == {"o": calls, "n": 1}, "wrong dispatch count")


def replay(rows, blocks):
    require(blocks > 0 and len(rows) == blocks * len(CASES), "expected complete blocks")
    for block in range(blocks):
        for pos, case in enumerate(order(block)):
            check(rows[block * len(CASES) + pos], case)
    print(len(rows), "native Rattle handover schedules checked")
    for case in ("direct-overlap", "overlap"):
        group = [r for r in rows if r["case"] == case]
        metrics = {"children_cpu_ms": [r["children_cpu_ms"] for r in group]}
        for name in ("o", "n"):
            metrics[name + "_rss_kib"] = [r["rss_kib"][name] for r in group]
        for name in ("reply_3", "o_exit", "reply_1"):
            if name in group[0]["ms_from_signal"]:
                metrics[name + "_ms"] = [r["ms_from_signal"][name] for r in group]
        for name, values in metrics.items():
            print(case, name, "min/median/max", *(round(f(values), 3) for f in (min, median, max)))
    print("old generation won", sum(r["case"] == "race" and r["clients"]["3"] == "o" for r in rows),
          "of", blocks, "racing accepts")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("samples", nargs="?", type=Path, default=Path(__file__).with_name("samples.jsonl"))
    parser.add_argument("--blocks", type=int, default=8)
    args = parser.parse_args()
    replay(list(map(json.loads, args.samples.read_text().splitlines())), args.blocks)
