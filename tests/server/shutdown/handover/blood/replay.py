"""Check the two-generation observations before comparing their costs."""
import json
from math import isfinite
from pathlib import Path
from statistics import median

from .run import CASES, PREPARE_MS, require


def check(row, case):
    t, clients = row["ms_from_signal"], row["clients"]
    limit = CASES[case]
    require(row["case"] == case and row["preparation_ms"] == limit, "changed schedule")
    require(t["signal"] == 0 and all(isfinite(x) and x >= 0 for x in t.values()), "invalid clock")
    require(all(n > 0 for n in row["rss_kib"].values()) and row["children_cpu_ms"] > 0, "missing cost")
    won = case == "race" and clients["3"] == "o"
    served = case in ("overlap", "spare", "pipeline", "race")
    expected = {"3": "n"}
    if won:
        expected = {"3": "o", "5": "n"}
    if case == "pipeline":
        expected["5"] = "suppressed"
    if case != "invalid":
        expected["1"] = "o" if served else "eof"
    if clients.get("1") == "reset" and expected.get("1") == "eof":
        expected["1"] = "reset"
    require(clients == expected, "wrong generation or client outcome")
    require(row["handlers"] == {"o": int(served) + int(won), "n": 1}, "wrong dispatch count")

    order = ["signal"]
    if limit > 0:
        order.append("prepared")
    if case in ("expiry", "idle"):
        require(limit - 1 <= t["first_ready"] <= t["draining"] <= limit + 1000, "expiry")
        order.append("first_ready")
    if not served and case != "invalid":
        order.append("draining")
    if won:
        order.append("reply_3")
    if case == "invalid":
        order.append("o_exit")
    elif not served and case != "direct-overlap":
        order.extend(["closed", "o_exit"])
    order.extend(["permit", "reply_5" if won else "reply_3", "replacement_done"])
    if case in ("overlap", "direct-overlap"):
        order.append("complete_head")
    if served or case == "direct-overlap":
        order.extend(["reply_1" if served else "closed", "o_exit"])
    order.append("n_exit")
    require(set(order) == t.keys() and [t[key] for key in order] == sorted(t.values()), "event order")
    if limit == PREPARE_MS:
        require(t["o_exit"] < limit, "old generation waited out preparation")


def replay(rows):
    require(len(rows) == 8 * len(CASES), "expected eight complete blocks")
    for i, row in enumerate(rows):
        block, position = divmod(i, len(CASES))
        cases = list(CASES)
        check(row, (cases if block % 2 == 0 else cases[::-1])[position])
    print(len(rows), "handover schedules checked")
    for case in ("direct-overlap", "overlap"):
        group = [r for r in rows if r["case"] == case]
        for name in ("reply_3", "o_exit"):
            times = [r["ms_from_signal"][name] for r in group]
            print(case, name, "ms min/median/max", *(round(f(times), 3) for f in (min, median, max)))
        print(case, "child CPU ms median", round(median(r["children_cpu_ms"] for r in group), 3))


if __name__ == "__main__":
    replay(list(map(json.loads, Path(__file__).with_name("samples.jsonl").read_text().splitlines())))
