"""Keep each strict first-reply result and reconstruct each traced vacancy independently."""
from pathlib import Path
import subprocess
import sys

from ....watch.batch.qualification.parked.cadence.dispatch.replay import verify
from ....watch.batch.replay import lean
from ..replay import (burst_result, check_run, controls, MS, passed, read,
                      require, socket_checks, watcher)
from .capture import schedule
from .trace import CASES

HERE = Path(__file__).parent


def rank(selections):
    data = "".join(" ".join(map(str, keys)) + "\n" for keys, _ in selections)
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Rank.lean"],
                                     text=True, input=data)
    require(list(map(int, result.splitlines())) == [k for _, k in selections], "Lean selection mismatch")


def trace(row, selections):
    slots, waiting = row["slots"], row["waiting"]
    events = iter(row["events"])
    startup, _, stamp, batch = next(events)
    require(startup == "A" and batch == 64 and stamp > 0, "missing startup")
    # The warmup opens each socket only after the preceding GET
    # succeeded. The slot vector need not follow accept order.
    owners = {}
    for index in range(slots):
        kind, place, began, batch = next(events)
        require(kind == "A" and batch == 64 and stamp < began, "missing warmup")
        require(0 <= place < slots and place not in owners, "duplicate owner")
        owners[place] = (began, index)
        stamp = began
    retired = []
    turns = []
    idle = {}
    while len(retired) < waiting:
        kind, notice, moved = next(events)
        require(kind == "N" and moved == 0 and stamp < notice, "missing first scan")
        require(not retired or stamp + 50*MS <= notice, "early following scan")
        cohort = {}
        for kind, *entry in events:
            if kind == "T":
                now, moved, quiet, share = entry
                break
            require(kind == "E", "missing snapshot")
            place, began, since = entry
            require(place not in cohort and owners[place][0] == began and began <= since, "wrong occupant")
            require(idle.setdefault(began, since) == since, "changed idle start")
            cohort[place] = since
        else:
            raise ValueError("incomplete scan")
        require(moved == 0 and quiet == 100*MS and notice + 50*MS <= now, "changed eligibility")
        require(all(since + quiet <= now for since in cohort.values()), "too young")
        # All incumbents completed a GET and settled before pressure.
        require(all(i >= slots or place in cohort for place, (_, i) in owners.items()), "missing incumbent")
        stamp = now
        pending = waiting-len(retired)
        filled = min(share, pending)
        require(0 < filled <= len(cohort), "empty turn")
        turns.append((len(cohort), pending, filled, share))
        for _ in range(filled):
            kind, place, began, since, closed = next(events)
            selections.append(([idle*slots+p for p, idle in cohort.items()], since*slots+place))
            oldest = min(cohort, key=lambda p: (cohort[p], p))
            require(kind == "R" and place == oldest and since == cohort.pop(place), "wrong idle rank")
            original, index = owners[place]
            require(original == began and index < slots and stamp < closed, "wrong retirement")
            retired.append(index)
            kind, target, stamp, count = next(events)
            require(kind == "A" and target == place and closed < stamp and count == 1, "missing inline refill")
            owners[place] = stamp, slots+len(retired)-1
    require(not list(events) and sorted(retired) == row["closed"], "trace and sockets disagree")
    return turns, retired


def review(path):
    builds, failures = {}, []
    for name in ("first", "repeat", "retry"):
        rows = read(path/f"{name}.jsonl")
        points = schedule(name == "repeat") if name != "retry" else [("shift", "joint"), ("shift", "plain")]
        for row, point in zip(rows, points, strict=True):
            program = point[-1]
            digest = row["sha256"]
            require(len(bytes.fromhex(digest)) == 32 and builds.setdefault(program, digest) == digest,
                    "changed binary")
            if point[0] == "shift":
                require((row["case"], row["name"]) == point, "wrong shift")
                if "error" in row:
                    require(not row["passed"], "missed error")
                else:
                    try:
                        socket_checks(row)
                    except ValueError as error:
                        if str(error) != "missing or unordered clock" or row["sent_ns"] <= row["target_ns"]:
                            raise
                        failures.append((name, *point, "late setup", (row["sent_ns"]-row["target_ns"])/MS))
                        continue
                    watcher(row, [])
                print(name, *point, row["passed"], row.get("duration_ms"))
                if not row["passed"]:
                    failures.append((name, *point, row.get("error", "return or deadline")))
                continue
            missed = (verify(row, point, builds) if program == "joint"
                      else burst_result(row, point, builds))
            if missed:
                failures.append((name, *point, missed))
            if "error" not in row:
                print(name, *point, "closed", len(row["closed"]), "reused", row["reused"],
                      "worst ms", round(max(e-s for s, _, e in row["stamps"])/MS, 3),
                      "server CPU ms", round(row["server_ns"]/MS, 3),
                      "client CPU ms", round(row["client_ns"]/MS, 3), "PSS KiB", row["pss_kib"])
    for row, point in zip(read(path/"controls.jsonl"), controls.schedule("joint"), strict=True):
        check_run(row, point, builds)
        case = row["case"]
        if not passed(case, row):
            failures.append(("control", *point))
        if case == "cost":
            print(case, row["block"], row["lost"], row["noticed"], row["admission"])
        if case in ("shift", "return"):
            print(case, row["block"], [round(w["duration_ms"], 3) for w in row["waves"]])
        if case == "split":
            print(case, row["block"], row["waiter_ms"])
    groups, selections = [], []
    for row, point in zip(read(path/"trace.jsonl"), CASES, strict=True):
        missed = verify(row, (0, *point, "whole", "trace"), builds)
        if missed:
            failures.append(("trace", *point, missed))
        turns, closed = trace(row, selections)
        groups.extend(turns)
        print("trace", *point, "turns", turns, "closed", closed)
    require(len(set(builds.values())) == 3, "need three distinct executables")
    lean(groups, limit=64)
    rank(selections)
    print(len(groups), "native turns and", len(selections), "idle selections match Lean")
    return failures


if __name__ == "__main__":
    failures = review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for failure in failures:
        print("FAIL", *failure)
    sys.exit(int(bool(failures)))
