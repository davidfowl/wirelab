"""Require both decision orders, full replies and reuse. Preserve every admission miss."""
from pathlib import Path
import sys
from unittest.mock import patch

from ..eligibility.replay import check as recent_check, read, wake
from .recent import points as recent_points
from .capture import problems, require, run, schedule, MS
from .qualify import points, shifted

HERE = Path(__file__).parent
PINS = {
    "stock_trace": "2fc7cf4a7f2a755b8c48cd8ea85ab3189c00c3a8370ad858f4b4c57bc74d1133",
    "safe_trace": "8b14440a34b29dd44f5e76f929382cbf9a9ed7e987dab6cb18fd8d11f03cc7c4",
    "stock": "5fb24a25311ea5714718f93e96c150bf95690bcf9daa42e042a0728559aeb299",
    "safe": "fd972d6d919139ba0be1fc2715a715e3dc6de1db5bab999f67532d3b22860ffe",
    "refill": "dd7a370218bf78eca0bab5730151c2b307b6d586b59deaaf831a497bc5644af4",
    "refill_trace": "2cc33ce490f1a22deba2294d25a08746f7649319c570cfbaa2230437798a7a08",
}


SESSION = {
    "refill": "dc6ad5fec12529d8c85312c6f1baf9ef9789c155acc387a1fdbde74f7753bfc8",
    "stock": "09e2c42f17471ff78f1c699d170dd7fd70c5334f8131c2cb52dbcb52f3d9ed9c",
}


def trace(row):
    slots = row["slots"]
    returning = row["returning"]
    events = row["events"]
    require(all(e[0] in ("A", "W", "C", "L", "N", "T", "R") for e in events), "event")

    def group(tag):
        return [e[1:] for e in events if e[0] == tag]

    accepts = group("A")
    require([a[2] for a in accepts] == list(range(-1, slots+1)), "wrong client")
    workers = {(slot, began): at for slot, began, at in group("W")}
    require(len(workers) == len(accepts) == len(group("W")), "worker count")
    last = 0
    for place, began, client, took in accepts:
        require(last < took <= began <= workers[place, began], "accept and visit order")
        if client == -1:
            require(workers[place, began] <= accepts[1][3], "late startup worker")
        if 0 <= client < slots:
            require(client == place and workers[place, began] <= row["oldest"], "initial seat")
        last = began
    place, began, _, took = accepts[-1]
    require(row["start"] <= took and workers[place, began] <= row["end"], "waiter bounds")
    claimed = False
    if returning:
        (saw, resumed, stamp, completed, result), = group("C")
        require(row["attempt"] <= saw <= resumed <= completed <= row["verified"], "worker order")
        claimed = row["announced"]
        require(result == (1 if claimed else 2), "claim and wire disagree")
        if claimed:
            require(row["attempt"] <= stamp <= completed, "move bounds")
            if row["arm"] == "stock_trace":
                require(stamp <= saw, "original move sample")
            else:
                require(stamp >= resumed, "fresh move sample")
            # The client closes all sockets after its reuse checks. When
            # the newcomer took seat zero, its own departure can also log L.
            (released,), *later = group("L")
            require(not later or (place == 0 and len(later) == len(later[0]) == 1 and
                                  later[0][0] >= row["end"]+300*MS), "unexpected second departure")
            require(completed <= released, "departure before decision")
        else:
            require(stamp == 0 and len(group("L")) <= 1 and
                    all(t >= row["end"]+300*MS for t, in group("L")), "false departure")
    else:
        require(not group("C") and not group("L"), "unexpected claim")
    if group("T"):
        (turn, confirmed, again), = group("T")
        (notice,), = group("N")
        require(row["start"] <= notice and notice+50*MS <= turn <= confirmed <= again <= took,
                "confirmation")
    elif group("N"):
        (notice,), = group("N")
        require(row["start"] <= notice <= took, "single notice")
    if group("R"):
        (slot, birth, check, freed), = group("R")
        require(group("T") and slot == place == int(returning) and birth == accepts[1+slot][1],
                "retired wrong owner")
        require(again <= check <= freed <= took, "retirement order")
    else:
        require(claimed and place == 0 and released <= took, "unaccounted vacancy")
    if returning and slots == 8:
        require(group("R") and saw <= check and began <= resumed and resumed-saw >= 350*MS,
                "worker did not resume after refill")
    if returning and slots == 9:
        require(group("T") and claimed and confirmed <= completed <= again and saw <= confirmed <= resumed
                and resumed-saw >= 165*MS and again-confirmed >= 300*MS, "missing watch pause")
        require((stamp//MS+100)*MS <= again <= released, "missing expiry order")
    return bool(group("R")) and claimed


def check(row, point):
    slots, returning, arm = point
    require((row["slots"], row["returning"], row["arm"]) == point and row["sha256"] == PINS[arm],
            "wrong schedule or program")
    issues = problems(row)
    if "error" in row:
        return issues
    require(row["oldest"]+10*MS <= row["start"] < row["sent"] <= row["end"], "send order")
    require(min(row["client_ns"], row["server_ns"], *row["pss"]) > 0 and len(row["pss"]) == 2,
            "missing cost")
    if returning:
        require(max(row["sent"], row["oldest"]+120*MS) <= row["awake"] <= row["attempt"]
                < row["put"] <= row["verified"] <= row["end"], "return order")
    require(row["reused"] == slots+1-len(row["closed"]), "missing reuse count")
    if arm.endswith("_trace"):
        double = trace(row)
        require(double == (row["closed"] == [0, 1]), "unmatched double close")
    else:
        require("events" not in row, "instrumented")
    return issues


def qualification(row, point, pins=PINS):
    if point[0] == "shift":
        with patch.dict(shifted.ARMS, clear=True):
            return wake.full.audit(row, point, pins.copy())
    issues = wake.full.burst_result(row, point, pins.copy())
    if "error" not in row:
        if any(z-x >= run.WINDOW for x, _, z in row["stamps"]) and "admission deadline" not in issues:
            issues.append("admission deadline")
        if not issues:
            require(not wake.verify(row, point, pins.copy()), "missing late reply")
    return issues


def review(folder=HERE):
    failed = []
    for name in ("probe", "trace", "trace-reverse", "plain", "plain-reverse", "refill-plain",
                 "refill-trace", "refill-trace-reverse"):
        plan = schedule(name.endswith("-reverse"), "trace" in name or name == "probe", name.startswith("refill"))
        if name == "probe":
            plan = [p for p in plan if p[-1] == "stock_trace"]
        for row, point in zip(read(folder/f"{name}.jsonl"), plan, strict=True):
            if issues := check(row, point):
                failed.append((name, point, issues))
    for arm in ("stock", "safe", "refill"):
        rows = list(read(folder/f"{arm}-first.jsonl"))
        if arm == "stock":
            require(len(rows) == 9, "wrong interrupted prefix")
            rows.extend(read(folder/"stock-shift.jsonl"))
        for row, point in zip(rows, points(arm, False), strict=True):
            if issues := qualification(row, point):
                failed.append((arm, point, issues))
    for row, point in zip(read(folder/"refill-reverse.jsonl"), points("refill", True), strict=True):
        if issues := qualification(row, point):
            failed.append(("reverse", point, issues))
    failed.extend(controls(folder, PINS))
    session = folder/"session"
    for order in ("first", "reverse"):
        plan = points("refill", order == "reverse")
        for row, point in zip(read(session/f"refill-{order}.jsonl"), plan, strict=True):
            if issues := qualification(row, point, SESSION):
                failed.append(("session", order, point, issues))
    failed.extend(("session", *r) for r in controls(session, SESSION))
    for row, point in zip(read(session/"recent.jsonl"), recent_points(), strict=True):
        if issues := recent_check(row, point, SESSION):
            failed.append(("recent", point, issues))
    return failed


def controls(folder, pins):
    failures = []
    for row, point in zip(read(folder/"refill-controls.jsonl"), wake.controls.schedule("refill"), strict=True):
        wake.check_run(row, point, pins.copy())
        if not wake.passed(row["case"], row):
            failures.append(("controls", point, row.get("error")))
    return failures


if __name__ == "__main__":
    failures = review(Path(sys.argv[1]) if len(sys.argv)>1 else HERE)
    for failure in failures:
        print("FAIL", *failure)
    sys.exit(int(bool(failures)))
