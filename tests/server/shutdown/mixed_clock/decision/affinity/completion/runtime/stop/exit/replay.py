"""Measure late portions up to the listener result, keeping the portable verdict."""
import argparse
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

from .......contended import TICK_MS
from .. import replay as stop
from ..replay import SECOND, ordered, require
from .capture import FIELDS, HERE, MODES


def timing(row):
    e = row.get("exit", {})
    require(e.keys() == set(FIELDS), "incomplete exit trace")
    w = row["writers"][0]
    h = stop.decisions.record(row["stop_report"]["host"], "stop", stop.HOST)
    start = round(row["portable"]["2"]["origin"] * SECOND)
    deadline = start + 2 * SECOND
    ordered(start, row["start"], row["clock"]["armed"], e["entered"], e["cancel"],
            w["transport"], w["returning"], e["disposed"], e["closed"], e["released"], h["listener"])
    # Only the forwarding callback belongs to this connection. A separate
    # observation on the host token does not locate entry to lifetime.Cancel.
    # This diagnostic registers the observer last on the same deadline
    # token. Its synchronous callback samples both writers before the
    # earlier registration for the still-live paused connection runs.
    ordered(row["clock"]["arm"] + SECOND - TICK_MS * 1_000_000, row["clock"]["callback"])
    ordered(start + 950_000_000, row["clock"]["callback"], row["decision"]["start"],
            row["decision"]["end"], row["third"]["start"], row["third"]["end"], e["entered"])
    ordered(e["cancel"], e["returned"], h["dumped"])
    ordered(w["returning"], w["observed"], w["printing"], w["printed"], h["joined"])
    require((w["sent"], w["cancelled"], w["written"]) == (0, 1, 0), "paused transport outcome")
    require("received" not in row and all(row[name][key] == 0
            for name in ("decision", "third") for key in ("released", "acknowledged", "receipt")),
            "unexpected lease control")
    mode = row["stop_delay"]
    require(mode in MODES, "unknown exit control")
    if mode == "forward":
        require(e["entered"] <= deadline < e["cancel"] and
                e["cancel"] - e["entered"] >= 1_200_000_000, "late forwarding")
    elif mode == "slot":
        require(max(e["closed"], w["printed"], e["returned"], row["lines"][3][1]) <= deadline
                < e["released"]
                and e["released"] - e["closed"] >= 1_200_000_000, "late slot release")
    marks = (start, e["cancel"], w["transport"], e["disposed"], e["closed"], e["released"], h["listener"])
    late = [max(0, b - max(deadline, a)) for a, b in zip(marks, marks[1:])]
    require(sum(late) == max(0, h["listener"] - deadline), "lost late time")
    return marks, late


def replay(records, controls=False):
    # Keep the stop-line replay's exact order, timeout, placement, reader
    # accounting and Lean check. Substitute only our two control names.
    with patch.object(stop, "CONTROLS", MODES):
        report = stop.replay(records, controls)
    rows = records if controls else records[:-1]
    cases = [timing(r) for r in rows]
    args = [",".join(map(str, marks)) for marks, _ in cases]
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                      HERE / "Exit.lean", *args], text=True, timeout=60)
    require(output.splitlines() == [" ".join(map(str, late)) for _, late in cases], "Lean partition")
    return list(zip(cases, report, strict=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    records = [json.loads(line) for line in args.path.read_text().splitlines()]
    results = replay(records, args.controls)
    print("ms: phase entered cancel transport disposed closed released listener readerCPU runnable lateParts")
    for row, ((marks, late), report) in zip(records, results):
        elapsed = [t - marks[0] for t in (row["exit"]["entered"], *marks[1:])]
        print(row.get("phase", row["stop_delay"]), *(round(t / 1e6, 3) for t in (*elapsed, *report[7:9], *late)))
