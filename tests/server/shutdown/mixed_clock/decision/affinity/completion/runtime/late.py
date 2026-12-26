"""Delay only the observer of an already received stop report."""
import argparse
import json
from pathlib import Path
from time import monotonic_ns, sleep
from unittest.mock import patch

from .capture import decisions, observe
from .replay import check, ordered, require


def delayed(app):
    receive = decisions.shutdown.control_line
    stamps = []

    def wait(proc, expected, **kwargs):
        line = receive(proc, expected, **kwargs)
        if expected == "stopped TimedOut 0":
            stamps.append(monotonic_ns())
            sleep(1.2)
            stamps.append(monotonic_ns())
        return line

    with patch.object(decisions.shutdown, "control_line", wait):
        row = observe(app, "none")
    return dict(observer=stamps, **row)


def verify(row):
    before, after = row["observer"]
    verdict = row["verdict"]
    require(verdict.get("type") == "TimeoutError" and "restart" not in verdict
            and verdict["error"].startswith("shutdown exceeded grace and scheduling allowance of 2000 ms"),
            "missing portable failure")
    require([s for s, _ in row["lines"]] == ["draining", "written 2", "written 3",
                                               "interrupted 1", "stopped TimedOut 0"],
            "unexpected report order")
    ordered(row["start"], row["lines"][2][1], row["start"] + 10**9)
    ordered(row["lines"][3][1], before, after, row["lines"][4][1])
    require(after - before >= 1_200_000_000 and before - row["start"] <= 2_000_000_000
            < after - row["start"], "observer did not cross deadline")
    require(check(row, []).keys() == {"2", "3"}, "missing writer clocks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    record = delayed(parser.parse_args().app.resolve())
    print(json.dumps(record, separators=(",", ":")), flush=True)
    verify(record)
