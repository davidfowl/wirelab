"""Keep the portable stop verdict and determine where task observation ran."""
import argparse
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

from ..replay import FIELDS, SECOND, TICK_MS, ordered, require, stop
from .capture import CONTROLS, PLACEMENTS

HERE = Path(__file__).parent


def timing(row, placement):
    require(row["placement"] == placement and placement in PLACEMENTS, "wrong observer placement")
    require(row["stop_delay"] in CONTROLS, "unknown observer control")
    forced = row["stop_delay"] == "sample"
    e, w = row["exit"], row["writers"][0]
    require(e.keys() == set(FIELDS), "incomplete exit trace")
    h = stop.decisions.record(row["stop_report"]["host"], "stop", stop.HOST)
    origin = round(row["portable"]["2"]["origin"] * SECOND)
    # A late stop has no portable per-reader summary. Still insist on
    # the measured read brackets and both reports within the grace.
    for key in ("2", "3"):
        a, b = row["client"][key]
        start, end = (round(t * SECOND) for t in row["portable"][key]["stamps"])
        require(a[0] <= start <= end <= b[0], "outside client reader bracket")
    require(row["lines"][2][1] < origin + SECOND, "report outside grace")
    deadline = origin + 2 * SECOND
    clock, second, third = row["clock"], row["decision"], row["third"]
    callback, first, last = clock["callback"], second["start"], third["end"]
    ordered(clock["arm"] + SECOND - TICK_MS * 1_000_000, callback)
    ordered(origin + 950_000_000, callback, first, second["end"], third["start"], last, h["dumped"])
    ordered(origin, row["start"], clock["armed"], callback, e["entered"], e["cancel"],
            w["transport"], w["returning"], e["disposed"], e["closed"], e["released"],
            h["listener"], h["joined"], h["dumped"], h["writing"])
    ordered(e["cancel"], e["returned"], h["dumped"])
    ordered(w["returning"], w["observed"], w["printing"], w["printed"], h["joined"])
    require((w["sent"], w["cancelled"], w["written"]) == (0, 1, 0), "paused transport outcome")
    require("received" not in row and all(d[k] == 0 for d in (second, third)
            for k in ("released", "acknowledged", "receipt")), "unexpected lease control")
    if placement == "inline":
        require(last <= e["entered"], "late inline sample")
    else:
        require(h["joined"] <= first, "premature joined sample")
        require(all(d["status"] == d["final"] for d in (second, third)), "pending after join")
    if forced:
        require(first <= deadline < second["end"] and second["end"] - first >= 1_200_000_000,
                "pause outside first sample")
    args = (PLACEMENTS.index(placement), deadline, callback, first, last, e["entered"],
            h["listener"], h["joined"], h["writing"])
    span = last - first
    expected = (span, h["writing"] - callback - span, int(first <= deadline < last))
    elapsed = (callback - origin, first - callback, span, e["entered"] - callback,
               h["listener"] - origin, h["writing"] - origin, row["lines"][4][1] - origin)
    return args, expected, elapsed


def replay(records, placement, controls=False):
    # Reuse the stop reader, transport, completion, worker clock and
    # portable checks. Only the observer's position relative to forwarding
    # changes, so the earlier paused-exit order is checked separately above.
    with patch.object(stop, "CONTROLS", CONTROLS):
        reports = stop.replay(records, controls)
    rows = records if controls else records[:-1]
    cases = [timing(row, placement) for row in rows]
    args = [",".join(map(str, stamps)) for stamps, _, _ in cases]
    out = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                   HERE / "Observer.lean", *args], text=True, timeout=60)
    require(out.splitlines() == [" ".join(map(str, v)) for _, v, _ in cases], "Lean observer intervals")
    return [elapsed + report[7:9] for (_, _, elapsed), report in zip(cases, reports, strict=True)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("placement", choices=PLACEMENTS)
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    data = [json.loads(line) for line in args.path.read_text().splitlines()]
    results = replay(data, args.placement, args.controls)
    print("ms: phase callback untilFirst pair untilForward listener writing stopLine readerCPU runnable")
    for row, values in zip(data, results):
        print(row.get("phase", row["stop_delay"]), *(round(v / 1e6, 4) for v in values))
