"""Validate both deadline controls and bound stop-line observation delay."""
import argparse
import json
from pathlib import Path
import re
import subprocess

from .. import replay as runtime
from ... import replay as completion
from ....replay import hashes, schedules
from .....replay import classify, decision
from ......load_results import common_start, exact_reads
from ......replay import BODY, SECOND, ordered, require
from .capture import CONTROLS, HOST, STOP, decisions

HERE = Path(__file__).parent
LATE = re.compile(r"shutdown exceeded grace and scheduling allowance of 2000 ms "
                  r"\(draining after (\d+\.\d) ms, stopped after (\d+\.\d) ms\)")


def timeout(row, start):
    verdict = row["verdict"]
    match = LATE.fullmatch(verdict.get("error", ""))
    require(match and verdict == {"error": match[0], "type": "TimeoutError"}, "missing original timeout")
    draining, elapsed = map(float, match.groups())
    names, times = zip(*row["lines"])
    require(names == ("draining", "written 2", "written 3", "interrupted 1", STOP), "report order")
    ordered(row["begin"], start, row["start"], row["clock"]["arm"], row["clock"]["armed"],
            *times[:3], start + SECOND)
    ordered(times[2], times[3], times[4], row["reads"]["1"]["resume"])
    ordered(start + 950_000_000, row["clock"]["callback"], row["decision"]["start"],
            row["decision"]["end"], row["third"]["start"], row["third"]["end"], times[4])
    common_start(start, start, [(draining, times[0], row["reads"]["2"]["resume"]),
                                (elapsed, times[4], row["reads"]["1"]["resume"])])
    require(elapsed >= 2000 and times[4] > start + 2 * SECOND, "missing late observation")
    require(0 < row["reads"]["1"]["bytes"] < BODY, "paused payload")
    for key in ("2", "3", "1"):
        clock, read = row["portable"][key], row["reads"][key]
        require(clock["origin"] == row["portable"]["2"]["origin"], "changed portable origin")
        resume, eof = (round(t * SECOND) for t in clock["stamps"])
        ordered(read["resume"], resume, read["first"], read["last"], read["eof"], eof, row["end"])
        writer = row["writers"][int(key) - 1]
        ordered(row["clock"]["arm"], writer["transport"], writer["returning"], writer["observed"],
                writer["printing"], writer["printed"], times[4])
        if key == "1":
            ordered(writer["printing"], times[3])
            require(writer["sent"] == 0 and writer["cancelled"] == 1, "paused writer")
            continue
        ordered(times[int(key)-2], read["resume"], eof, times[int(key)-1])
        ordered(writer["printing"], times[int(key)-1])
        require(row["reads"][key]["bytes"] == BODY, "short readable payload")
        d = row["decision" if key == "2" else "third"]
        decision(row, key, d, True)
        require(d["passed"] == 1, "failed readable write")
    require(row["writers"][0]["written"] == 0, "paused write succeeded")


def bounds(row):
    r = row["stop_report"]
    h = decisions.record(r["host"], "stop", HOST)
    writing, printed = h["writing"], h["printed"]
    received, returned = r["received"], r["returned"]
    # RunSlots joins the active slots. ProduceAsync drains a busy write
    # before disposing the response buffer and returning to its slot.
    ordered(row["clock"]["armed"], *(h[k] for k in HOST), row["end"])
    ordered(max(w["returning"] for w in row["writers"]), h["listener"])
    ordered(max(c["disposed"] for c in row["completion"].values()), h["listener"])
    ordered(max(w["printed"] for w in row["writers"]), h["joined"])
    ordered(writing, received, returned)
    before, after = r["before"], r["after"]
    ordered(row["lines"][3][1], before[0], r["checked"], received, after[0],
            returned, row["lines"][4][1], row["end"])
    # Only the stop line remains before restart. No other reader can drain it.
    size = len(STOP.encode("ascii")) + 1
    n = r["pending"]
    require(type(n) is int and 0 <= n <= size and (not n or writing <= r["checked"])
            and (n == size or printed >= before[0]), "impossible stop pipe count")
    earlier = row["reports"]["3"]["after"]
    for i in (1, 2):
        require(type(before[i]) is int and type(after[i]) is int
                and earlier[i] <= before[i] <= after[i], "reversed client counters")
    cpu, wait = (after[i] - before[i] for i in (1, 2))
    first = row["client"]["2"][0]
    require(sum(after[i] - first[i] for i in (1, 2)) <= row["end"] - row["begin"],
            "impossible client charge")
    start = round(row["portable"]["2"]["origin"] * SECOND)
    limit = start + 2 * SECOND
    if row["stop_delay"] == "host":
        require(h["dumped"] <= limit < writing and writing - h["dumped"] >= 1_200_000_000,
                "host delay did not cross deadline")
    if row["stop_delay"] == "reader":
        require(received <= limit < returned and returned - received >= 1_200_000_000,
                "reader delay did not cross deadline")
    args = (writing, printed, received, returned)
    lo, hi = returned - min(printed, received), returned - writing
    values = (h["listener"] - start, h["joined"] - h["listener"], h["dumped"] - h["joined"],
              writing - start, printed - start, received - start, returned - start, cpu, wait, lo, hi)
    return args, (lo, hi), values


def replay(data, controls=False):
    if controls:
        rows = data
        require([r["stop_delay"] for r in rows] == list(CONTROLS), "control order")
        hashes(rows[0]["binaries"], {"checks", "library"})
        masks = rows[0]["masks"]
        require(masks.keys() == {"client", "server"} and all(len(v) == 1 and type(v[0]) is int
                and v[0] >= 0 for v in masks.values()) and masks["client"] != masks["server"],
                "control CPUs")
        previous = 0
        for row in rows:
            require(row["binaries"] == rows[0]["binaries"], "control binary changed")
            require(row["masks"] == rows[0]["masks"] and row["before"] == row["after"] == {},
                    "control placement")
            require(all(clock["before"] == clock["after"] == {} for key, clock
                        in row["portable"].items() if key != "1"), "build in control")
            ordered(previous + 1, row["begin"], row["start"], row["end"])
            previous = row["end"]
            schedules(row)
            completion.check(row)
            if row["stop_delay"] == "none":
                require(classify(row) == "passed", "ordinary control failed")
                exact_reads(dict(row, traced=True), row["start"], [
                    (row["verdict"]["stop_ms"], row["lines"][4][1], row["reads"]["1"]["resume"])])
            else:
                timeout(row, round(row["portable"]["2"]["origin"] * SECOND))
        runtime.clocks(rows)
    else:
        rows = data[:-1]
        require(all(r["stop_delay"] == "none" for r in rows), "forced native trial")
        runtime.replay(data)
    require(all(r["clock"]["frequency"] == SECOND and r["hold"] == r["delay"] == "none"
                and r["worker_clock"] == "cpu" for r in rows), "wrong clock or forced writer")
    cases = [bounds(row) for row in rows]
    args = [",".join(map(str, sample)) for sample, _, _ in cases]
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Report.lean", *args],
                                     text=True, timeout=60)
    require(output.splitlines() == [f"{lo} {hi}" for _, (lo, hi), _ in cases], "Lean delay bounds")
    return [values for _, _, values in cases]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    records = [json.loads(line) for line in args.path.read_text().splitlines()]
    results = replay(records, args.controls)
    print("ms: phase listener joinSpan dumpSpan writing printed received returned readerCPU runnable low high")
    for row, values in zip(records, results):
        print(row.get("phase", row["stop_delay"]), *(round(v / 1e6, 3) for v in values))
