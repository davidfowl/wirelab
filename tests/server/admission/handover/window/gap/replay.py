"""Audit the schedules, checked replies and assumptions of Gap.budget."""
from collections import Counter
from pathlib import Path
from statistics import median
import sys

from ...clock.replay import ordered, require
from ..attribution.report import records
from ..attribution.trace import validate_stages
from ..replay import audit
from .oracle import thresholds
from .run import BUILDS, schedule

HERE = Path(__file__).parent
MS = 1_000_000
INDEX = {"current": 0, "gap": 1, "window": 2}


def charge(row):
    # Check the premises on observed selections. The OS need not provide
    # these poll bounds. Charge excess time and the entire remaining reply.
    first, second = [e for e in row["events"] if e[-1]]
    worker, mine, at, moved = first[:4]
    start, finish = row["start_ns"], row["received_ns"]
    ready = max(start, moved + 400 * MS)
    require(first[-1] == 1 and second[-1] == 3 and second[:2] == [worker, mine]
            and moved == second[3] and mine <= moved, "different idle intervals or moves")
    ordered([ready, at, second[2], finish])
    used = (max(0, moved - start) + max(0, at - ready - 100 * MS)
            + max(0, second[2] - at - 50 * MS) + finish - second[2])
    require(used < 450 * MS, "poll and reply budget exhausted")
    return used


def check_rank(events, choice):
    # In this schedule A hands over once and the ninth peer holds a
    # partial request. Earlier samples may still include A. Restrict
    # the comparison to workers observing the selected handover.
    peers = {(e[0], e[1]) for e in events if e[3] == choice[3] and e[2] <= choice[2]}
    require(len(peers) == len({worker for worker, _ in peers}) == 7, "incomplete idle group")
    require(choice[1] == min(mine for _, mine in peers), "newer peer selected")


def check_trace(rows):
    samples, counts = validate_stages(rows)
    answers = iter(thresholds(event[1:4] for event in samples))
    charges = []
    for r, totals in zip(rows, counts, strict=True):
        require(r["events"], "missing idle samples")
        for e in r["events"]:
            require(e[4] == next(answers)[INDEX[r["policy"]]], "wrong threshold")
        retired = r["case"] == "waiter" or not r["passed"]
        require(totals["retired"] == int(retired), "retirement count")
        if retired:
            [final] = [e for e in r["events"] if e[-1] == 3]
            for choice in r["events"]:
                if choice[-1] in (1, 3):
                    check_rank(r["events"], choice)
            ordered([r["start_ns"], final[2], r["received_ns"]])
            if r["case"] == "reuse":
                # Check even a perfectly punctual returning client would
                # have been due after the second decision's clock sample.
                require(final[2] < r["target_ns"], "late wake may explain loss")
            elif r["policy"] == "gap":
                charges.append(charge(r))
    return len(samples), charges


def verify(row, point, trace):
    keys = ("block", "case", "delay_ms", "load", "build", "policy")
    require(tuple(row[k] for k in keys) == point and row["kind"] == "plain", "trial order")
    require(("events" in row) == trace, "wrong logging mode")
    case, delay = row["case"], row["delay_ms"]
    if case == "fixed":
        require(row["batches"] == 640 and row["least"] == 40 and row["elapsed_ns"] < 10**10,
                "unequal work")
        require(all(type(row[k]) is int and row[k] >= 0 for k in
                    ("lost", "lost_new", "noticed", "announced", "last_announced", "reconnects"))
                and row["last_announced"] <= 16 and row["reconnects"] == row["announced"]
                - row["last_announced"] + row["noticed"] + row["lost"] + row["lost_new"],
                "wrong reconnects")
        audit(dict(row, case="crowded"))
    else:
        audit(row, reuse_ns=delay * MS)
    if case == "waiter":
        require(row.get("move_delay_ms", 0) == delay, "wrong delay")
        if delay:
            ordered([row["delay_start_ns"] + delay * MS, row["delay_end_ns"], row["start_ns"]])


def replay(directory=HERE):
    rows, header = [], None
    for group in ("trace", "silent", "controls"):
        info, *batch = records(group, directory)
        hashes = info["hashes"]
        require(info["group"] == group and len(set(info["cpus"])) == 2, "invalid schedule")
        require(set(hashes) == set(BUILDS) and len(set(hashes.values())) == 2
                and all(len(s) == 64 and int(s, 16) >= 0 for s in hashes.values()), "invalid builds")
        if header is None:
            header = info
        require(hashes == header["hashes"] and info["cpus"] == header["cpus"], "build or CPU changed")
        for r, point in zip(batch, schedule(group), strict=True):
            verify(r, point, group == "trace")
        rows.extend(batch)
    return rows, *check_trace([r for r in rows if "events" in r])


if __name__ == "__main__":
    rows, samples, charges = replay(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    print(len(rows), "launches,", samples, "idle checks, max charged ms", max(charges) / MS)
    print("misses", Counter((r["policy"], r["case"], r["delay_ms"], r["error"])
                            for r in rows if not r["passed"]))
    for build, policy in [("runtime", p) for p in INDEX] + [("plain", "gap")]:
        subset = [r for r in rows if r["build"] == build and r["policy"] == policy]
        for load in ("shared", "competing"):
            fixed = [r for r in subset if r["case"] == "fixed" and r["load"] == load]
            print(build, policy, load, "median server us per reply",
                  round(median(r["server_ns"] / 640_000 for r in fixed), 1),
                  "max peak KiB", max(r["peak_kib"] for r in fixed))
