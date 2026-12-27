"""Reconstruct each cutoff crossing before checking the control label (#337)."""
import argparse
import json
from pathlib import Path
import re

from ..replay import MS, ordered, require

TRIALS = Path(__file__).with_name("trials.jsonl")
MODES = ("normal", "before", "after", "timer")


def crossing(row):
    """Use only events on the shared monotonic timeline, in nanoseconds."""
    host = row["host"]
    stop, checked = row["stop"], row["checked"]
    cutoff = stop + 1350 * MS
    require(row["grace"] == 1000 and host["frequency"] == 1000 * MS, "wrong clock or grace")
    reader, second, third = host["readers"]
    require(reader["id"] == 1 and second is third is None, "expected one reader")
    ordered(reader["start"], reader["arm"], reader["armed"], reader["reading"], stop,
            host["arm"], host["armed"], row["draining"], row["waiting"], row["reading"],
            row["received"], checked)
    ordered(host["armed"], host["fired"], host["callback"], reader["observed"],
            reader["printing"], reader["printed"])
    ordered(reader["printing"], row["received"])
    ordered(host["callback"], reader["settled"])
    require(host["armed"] + 1000 * MS < cutoff, "late grace arm")
    require(min(host["fired"], row["waiting"]) >= stop + 950 * MS, "premature grace")
    require(reader["due"] == reader["start"] + 2000 * MS and reader["observed"] < reader["due"]
            and reader["fired"] == reader["callback"] == 0, "body timer overlap")
    require(reader["result"] == "failed" and reader["outcome"] == "Cancelled", "wrong read outcome")

    if checked < cutoff:
        return "normal"
    if reader["printed"] < cutoff <= row["reading"]:
        return "before"
    if row["received"] < cutoff:
        return "after"
    if host["fired"] < cutoff <= host["callback"]:
        return "timer"
    return "inconclusive"


def check(row):
    step = crossing(row)
    require(step in MODES and step == row["mode"], "control did not isolate the expected interval")
    require(row["host"]["delay_ms"] == (400 if step == "timer" else 0), "wrong timer control")
    result = row["verdict"]
    require(result["id"] == f"shutdown.{row['phase']}.expire", "wrong case")
    require(result["passed"] is (step == "normal"), "wrong portable verdict")
    reader = row["host"]["readers"][0]
    earliest_stop = max(row["checked"], reader["printed"], reader["settled"])
    if step == "normal":
        require(result["restart"] is True and result["schedules"] == 1 and "error" not in result,
                "incomplete normal schedule")
        # The observer rounds normal stop and read durations to tenths of a ms.
        require(950 <= result["stop_ms"] <= 2000
                and earliest_stop <= row["stop"] + result["stop_ms"] * MS + 50_002, "wrong stop time")
        paused = row["checked"] - result["read_ms"] * MS
        require(reader["reading"] - 50_002 <= paused <= row["stop"] + 50_002, "wrong read time")
    else:
        ordered(earliest_stop, row["stopped"], row["stop"] + 2000 * MS)
        require(row["timed_out"] is True and result["grace_ms"] == 1000, "missing timed out stop")
        for name, field in (("draining", "draining_ms"), ("waiting", "report_wait_start_ms"),
                            ("checked", "report_checked_ms")):
            # The portable result rounds to microseconds. Allow two ns for float conversion.
            require(abs(result[field] * MS - (row[name] - row["stop"])) <= 502, "wrong " + field)
        require(result["error"] == f"checked failed read report at {result['report_checked_ms']:.3f} ms "
                "since stop (required below 1350 ms)", "wrong failure")


def replay(rows):
    plan = [("read", m) for m in MODES] + [("trailers", m) for m in reversed(MODES)]
    require([(x["phase"], x["mode"]) for x in rows] == plan, "incomplete or reordered trials")
    hashes = rows[0]["hashes"]
    require(set(hashes) == {"Http11.dll", "Checks.dll"}
            and all(re.fullmatch("[0-9a-f]{64}", h) for h in hashes.values()), "missing binary hashes")
    last = 0
    for row in rows:
        require(row["hashes"] == hashes and last < row["stop"], "mixed builds or clocks")
        check(row)
        last = row["checked"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, nargs="?", default=TRIALS)
    rows = list(map(json.loads, parser.parse_args().source.read_text().splitlines()))
    replay(rows)
    print("phase     control  delivered  caught  printed  received  checked (ms since stop)")
    for row in rows:
        host = row["host"]
        reader = host["readers"][0]
        stamps = host["callback"], reader["observed"], reader["printed"], row["received"], row["checked"]
        print(f"{row['phase']:9} {row['mode']:7}", *(f"{(t - row['stop']) / MS:8.2f}" for t in stamps))
