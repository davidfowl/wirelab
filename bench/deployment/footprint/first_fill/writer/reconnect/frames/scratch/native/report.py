"""Recount ordinary GETs and the separate allocation diagnostics."""
from pathlib import Path
import re
import sys
from unittest.mock import patch

from bench.deployment.footprint.conserve import report as gates
from .... import report as turnover
from ....idle import report as paired
from .run import ARMS, artifacts, files, schedule

HERE = Path(__file__).parent


def check(pins, rows, live=None):
    turnover.require(set(pins) == files() and
                     all(isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v) for v in pins.values())
                     and len(set(pins.values())) == len(pins), "artifact list")
    if live is not None:
        turnover.require(artifacts(live) == pins, "files differ from capture")
    turnover.validate(rows, schedule(), pins)


def compare(rows):
    # The earlier comparison groups by arm name, not launch position. Only
    # the middle member of each stock / candidate / repeat triple changes.
    with patch.object(paired, "ARMS", ARMS):
        return list(paired.compare(rows, 1))


def report(folder=None):
    pins, rows = turnover.base.read((folder or HERE) / "trials.jsonl")
    check(pins, rows, folder)
    turnover.verify(rows)
    gates.verify(compare(rows))
    print("arm, late waves by batch, late despite short span, longest streak,",
          "inherited lag %, throttled periods / us")
    for arm in ARMS:
        groups = [r["cycles"][0] for r in rows if r["server"] == arm]
        paced = turnover.base.paced
        _, short, longest, inherited = paced.delays(groups)
        print(arm, [paced.clocks.check(g) for g in groups], short, longest, inherited,
              *(sum(g["cgroup"][key] for g in groups) for key in ("nr_throttled", "throttled_usec")))

    print("probe, batch, B/paced GET, MiB allocated idle to quiet, post-GC used MiB open / empty")
    for row in rows:
        if row["server"] in ARMS:
            continue
        group = row["cycles"][0]
        paced_bytes = group["end"]["gc"]["allocated"] - group["warm"]["gc"]["allocated"]
        before_gc = group["quiet"]["gc"]["allocated"] - row["idle"]["gc"]["allocated"]
        print(row["server"], row["batch"], round(paced_bytes / group["checked"], 2),
              round(before_gc / 2**20, 3),
              *(round(group[k]["gc"]["used"] / 2**20, 3) for k in ("collected", "empty_collected")))


if __name__ == "__main__":
    report(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None)
