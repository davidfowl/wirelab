"""Check each whole build episode before comparing the two observer configurations."""
import json
from pathlib import Path
from statistics import median
import sys

from .replay import BODY, check, ordered, require


def validate(rows, summary):
    n = summary["pairs"]
    require(n > 0 and summary["builds"] == "completed" and summary["ticks"] > 0
            and len(rows) == n * 8, "incomplete build episode")
    previous = {}
    for i, row in enumerate(rows):
        pair = i // 2 + 1
        phase = "before" if pair <= n else "during" if pair <= 3 * n else "after"
        require(row["pair"] == pair and row["phase"] == phase
                and row["traced"] is (i % 2 == pair % 2), "unmatched trial")
        jobs = {"rattle", "blood"} if phase == "during" else set()
        require(row["before"].keys() == row["after"].keys() == jobs, "wrong build conditions")
        for job in jobs:
            start, end = row["before"][job], row["after"][job]
            require(type(start) is int and type(end) is int and previous.get(job, 0) <= start < end,
                    "no measured build progress")
            previous[job] = end
        v = row["verdict"]
        require("error" not in v and v["restart"] is True and 950 <= v["stop_ms"] <= 2000,
                "unsuccessful portable schedule")
        blocked, second, third = v["bodyBytes"]
        late, eof2, eof3 = v["reader_eof_ms"]
        require(0 < blocked < BODY and second == third == BODY
                and 0 < eof2 <= eof3 <= 1000 and late >= v["stop_ms"], "invalid delivery")
        if row["traced"]:
            require(row["hold"] == "none", "injected delay")
            check(row)
            ordered(row["begin"], row["start"], row["lines"][-1][1], row["end"])
        if i:
            ordered(rows[i - 1]["end"], row["begin"])
        last = row["begin"]
        for peer in ("2", "3"):
            a, b = row["client"][peer]
            ordered(last, a[0], b[0], row["end"])
            require(0 <= a[1] <= b[1] and 0 <= a[2] <= b[2], "backwards schedstat counters")
            if row["traced"]:
                read = row["reads"][peer]
                ordered(read["resume"], a[0], read["first"], read["eof"], b[0],
                        row["lines"][int(peer) - 1][1])
            last = b[0]


def load(path):
    *rows, summary = map(json.loads, Path(path).read_text().splitlines())
    validate(rows, summary)
    return rows


def show(rows):
    print("phase adapter count | reader 3 EOF, host stop, client CPU, client queued (median and range in ms)")
    for phase in ("before", "during", "after"):
        for traced in (False, True):
            metrics = []
            for row in rows:
                if row["phase"] == phase and row["traced"] == traced:
                    v = row["verdict"]
                    cpu, queue = (sum(b[k] - a[k] for a, b in row["client"].values()) / 1e6 for k in (1, 2))
                    metrics.append([v["reader_eof_ms"][2], v["stop_ms"], cpu, queue])
            print(phase, "trace" if traced else "plain", len(metrics),
                  *(f"{median(xs):.1f} ({min(xs):.1f}-{max(xs):.1f})" for xs in zip(*metrics)))


if __name__ == "__main__":
    show([row for path in sys.argv[1:] for row in load(path)])
