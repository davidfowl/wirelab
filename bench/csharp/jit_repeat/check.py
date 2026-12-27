"""Keep timing conditional on actual tier and blocking-handler results."""
import json
from pathlib import Path
import sys

from bench.csharp.early_tier.run import ARMS, pins
from bench.scale.kestrel.dated.report import require
from .dispatch import validate
from .records import read, SESSION, WATCH, WRITE


def check_tiers(index, events):
    for method in (SESSION, WATCH, WRITE):
        tier = "FullOpts" if (index, method) in ((1, SESSION), (3, WATCH)) else "Instrumented Tier0"
        require(events[method][0][:2] == (0, tier), "startup tier")
    if index == 3:
        require(len(events[WATCH]) == 1, "Watch compiled again")


def controls(base, ids, session):
    require(session["early"] != ids["early"] and dict(session, early=ids["early"]) == ids, "shared stock and host")
    probes = list(map(json.loads, (base / "dispatch.jsonl").read_text().splitlines()))
    for arm, row in zip(ARMS, probes, strict=True):
        validate(row, arm, ids)
    reports = []
    for i in range(4):
        report = read(base, i, ids if i == 3 else session)
        check_tiers(i, report[2])
        reports.append(report)
    require(any(len(reports[i][2][WATCH]) > 1 for i in (0, 2)), "no stock repeat observed")
    return reports


if __name__ == "__main__":
    base, session, watch = (Path(x).resolve() for x in sys.argv[1:])
    for i, (counts, total, events) in enumerate(controls(base, pins(watch), pins(session))):
        print(i, counts, total, dict(events))
