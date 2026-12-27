"""Decide startup timing separately from the strict process-peak verdict."""
import gzip
import json
from pathlib import Path
import sys

from .. import replay as budget

HERE = Path(__file__).parent
ARCHIVES = (HERE / "first.jsonl.gz", HERE / "second.jsonl.gz")


def positive(values):
    return all(type(v) is int and v > 0 for v in values)


def window(batch, w, identity):
    before, after = w["before"], w["after"]
    if type(w["queued"]) is not int or w["queued"] != batch["queued"]:
        raise ValueError("wrong batch")
    for status in (before, after):
        pid = status["identity"]
        if len(pid) != 2 or not positive(pid) or tuple(pid) != identity:
            raise ValueError("different process")
        if (not positive([status["VmRSS"], status["VmHWM"]])
                or status["VmRSS"] > status["VmHWM"]):
            raise ValueError("invalid status")
    if not positive([after["Rss"], after["Pss"]]) or after["Pss"] > after["Rss"]:
        raise ValueError("invalid rollup")
    clocks = [batch["measured"][-1]["closed"], before["enter"], before["stamp"],
              w["begin"], w["end"], after["enter"], after["stamp"], after["rollup"]]
    if not positive(clocks) or any(a >= b for a, b in zip(clocks, clocks[1:])):
        raise ValueError("memory barrier order")
    return sorted((before["VmHWM"], after["VmHWM"]))


def corroborated(old, new, first, second):
    return first[0] <= old <= first[1] and second[0] <= new <= second[1] and second[1] < first[0]


def inspect(rows, seen):
    cells, drops = budget.checked(rows)
    ranges = {}
    rss = []
    gaps = []
    for index, row in enumerate(rows, 1):
        a, b = row["windows"]
        identity = tuple(a["before"]["identity"])
        if identity in seen:
            raise ValueError("repeated process")
        seen.add(identity)
        x, y = row["batches"]
        ranges[index] = window(x, a, identity), window(y, b, identity)
        if a["after"]["rollup"] >= y["warmups"][0]["offer"]:
            raise ValueError("second queue overlaps observation")
        for w, batch in ((a, x), (b, y)):
            rss.append(w["after"]["Rss"])
            gaps.append(w["after"]["Rss"] - batch["rss"])
    confirmed = [corroborated(old, new, *ranges[i]) for i, old, new in drops]
    return cells, drops, ranges, confirmed, rss, gaps


def load(path):
    with (gzip.open(path, "rt") if path.suffix == ".gz" else path.open()) as stream:
        return [json.loads(line) for line in stream]


def decide(series):
    first, second = series
    seen = set()
    passed = True
    for label, rows in (("first", first), ("second", second)):
        cells, drops, ranges, confirmed, rss, gaps = inspect(rows, seen)
        if rows[0]["hashes"] != first[0]["hashes"]:
            raise ValueError("different build between runs")
        print(label)
        timed = budget.timing_report(cells)
        print("max observed smaps RSS", max(rss), "bytes; rollup minus .NET RSS", min(gaps), max(gaps))
        windows = [(w, b) for row in rows for w, b in zip(row["windows"], row["batches"], strict=True)]
        for field, source in (("peak", "VmHWM"), ("rss", "VmRSS")):
            samples = [(w["before"][source], b[field], w["after"][source]) for w, b in windows]
            print(source, "within-pause decreases", sum(a > b for a, _, b in samples),
                  "outside brackets", sum(not min(a, b) <= value <= max(a, b) for a, value, b in samples))
        print("VmHWM decreases between pauses",
              sum(a["after"]["VmHWM"] > b["before"]["VmHWM"] for a, b in (r["windows"] for r in rows)))
        for (i, old, new), ok in zip(drops, confirmed, strict=True):
            print("process", i, "drop", old, new, "HWM bounds", *ranges[i],
                  "corroborated" if ok else "UNEXPLAINED")
        print("strict peak", "REJECT" if drops else "pass")
        passed &= timed and all(confirmed)
    return passed


if __name__ == "__main__":
    paths = list(map(Path, sys.argv[1:])) or ARCHIVES
    if not decide(map(load, paths)):
        raise SystemExit("startup evidence rejected")
    print("both local timing runs passed with no unexplained peak drops")
