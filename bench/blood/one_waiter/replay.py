"""Replay the unchanged acceptance checks and an additional no-extra-loss check."""
from pathlib import Path
import subprocess
import sys

from tests.server.admission.handover.window.watch.batch.replay import read, sockets
from .build import ARMS, CHANGES, FAULTS
from .capture import check, points, require
from . import guard, trace

HERE = Path(__file__).parent
MS = 1000000
PINS = {
    "stock": "09e2c42f17471ff78f1c699d170dd7fd70c5334f8131c2cb52dbcb52f3d9ed9c",
    "refill": "dc6ad5fec12529d8c85312c6f1baf9ef9789c155acc387a1fdbde74f7753bfc8",
    "veto": "fcd983699474c451803a09a5982e2d04bbe0f3ac6646515a2d3a176f5323c35c",
    "fault0": "a26da236408e33a313f2739fd0f119f370672bd9babab323d6b13ffb7566e52b",
    "fault1": "cb4e4a250a51b2880bddcb171079d8c1fc8154450f6dd02b57d43df94e7c4c77",
    "fault2": "58c1c057232884e5050c0a7c826e93f8ce05241f064af135ec612de4e8490974",
    "fault3": "0eb94ee806d0c29d23940f59088ba5c7ec06e295874c2a00bde5e64fa6607eb9",
    "fault4": "03b5e72cb732c5a2ce77d4682794f16d62dd1cefd23cd357fd7efed43720a999",
    "refill_trace": "61d3ba700221287eda64231ef41ae4e9fc2eaa49311c7653930118345332f7c6",
    "veto_trace": "a06ca389b0b8d846c7e56e80ce24e2a2d96586a76e45f971e7e3ac5c052ec93b",
}


def projection():
    raw = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Turn.lean"],
                                  text=True, timeout=120)
    result = {}
    for line in raw.splitlines():
        slots, waiting, *values = map(int, line.split())
        result[slots, waiting] = dict(zip(ARMS, values, strict=True))
    require(len(raw.splitlines()) == len(result) == 9, "incomplete projection")
    return result


def audit(row, point, projected, diagnostic=False):
    slots, waiting, arm = point
    require((row["slots"], row["waiting"], row["arm"]) == point, "launch order")
    require(row["sha256"] == PINS[arm + ("_trace" if diagnostic else "")], "binary")
    require("error" not in row, "incomplete")
    sockets(row, slots, waiting)
    require(row["client_ns"] > 0, "client clock")
    retired = len(row["closed"])
    require(retired == projected[slots, waiting][arm], "unexpected displacement")
    return retired - waiting


def handover(row, arm):
    require(row["arm"] == arm and row["slots"] == 8 and row["waiting"] is None, "handover")
    require(row["sha256"] == PINS[arm] and "error" not in row, "handover build or failure")
    change = FAULTS.get(arm)
    expected = CHANGES[change][-1] if change else None
    phases = [("crowded", 16, 3, .05, 1, 1), ("full", 8, 1.5, 0, 2, 1), ("paired", 16, 1.5, .05, 3, 2)]
    trials = row["rows"]
    require(1 <= len(trials) <= len(phases), "phase count")
    for i, trial in enumerate(trials):
        phase, clients, seconds, slow, seed, batch = phases[i]
        require(trial["workload"] == dict(clients=clients, seconds=seconds, slow=slow,
                                           seed=seed, batch=batch), "workload")
        obs = trial["observed"]
        require((obs["clients"], obs["seed"], obs["slow"]) == (clients, seed, slow), "observation")
        require(0 <= obs["least"] <= obs["most"] and
                obs["most"]+(clients-1)*obs["least"] <= obs["replies"] <=
                obs["least"]+(clients-1)*obs["most"], "reply counts")
        require((obs["shortest_ms"] is None) == (obs["announced"] == 0), "announcement age")
        seen = check.violation(phase, obs)
        if change is None:
            require(obs["least"] > 0 and all(obs[k] == 0 for k in ("lost", "lost_new", "noticed", "cut")),
                    "lost owner or no progress")
        if i+1 < len(trials):
            require(not seen, "earlier failure")
    require(row["result"] == seen == expected, "wrong verdict")
    if seen is None:
        require(len(trials) == len(phases), "short success")
    if seen == check.SILENT:
        require(obs["lost"] or obs["noticed"], "only fresh losses")
    if seen == check.CUT:
        require(obs["cut"], "missing cut")
    return seen


def turnover(row):
    # The readiness probe occupies the first accepted socket. Require
    # another 24 original clients and then the known new client ports.
    events = row["events"]
    waiting = row["waiting"]
    require(all(e[0] in {"A", "S", "E", "W", "N", "T", "D", "R"} for e in events), "event type")
    accepts = [e for e in events if e[0] == "A"]
    require([e[3] for e in accepts] == list(range(-1, 24+waiting)), "client identity")
    require({e[1] for e in accepts[1:25]} == set(range(24)), "warm seats")
    workers = [e for e in events if e[0] == "W"]
    stores = [e for e in events if e[0] == "S"]
    visits = {(p, b): t for _, p, b, t in workers}
    require(len(visits) == len(workers) == len(accepts), "worker count")
    previous = 0
    for (_, place, began, _, took), (_, slot, stamp, ok, end) in zip(accepts, stores, strict=True):
        require((place, began, 1) == (slot, stamp, ok), "watch registration")
        require(0 <= place < 24 and previous < took <= began <= end, "accept order")
        require(visits.get((place, began), 0) >= end, "missing visit")
        previous = end

    # The watcher is single threaded. Worker messages may interleave.
    start, = [i for i, e in enumerate(events) if e[0] == "N"]
    require(not any(e[0] in ("R", "D", "T") for e in events[:start]), "early retirement")
    # Require the observed startup and serial warmup order, including
    # every empty attempt. Exclude the readiness socket from the owners.
    require("".join(e[0] for e in events[:start] if e[0] != "W") == "ASE"*24+"AS",
            "warmup sequence")
    occupied = set()
    clock = 0
    for event in events[:start]:
        if event[0] == "A":
            _, place, _, client, took = event
            require(place not in occupied and clock < took, "occupied at warmup")
            if client >= 0:
                occupied.add(place)
        elif event[0] == "S":
            clock = event[-1]
        elif event[0] == "E":
            _, place, took, empty, retry = event
            require(0 <= place < 24 and place not in occupied and clock < took <= empty and retry == 0,
                    "warmup vacancy")
            clock = empty
    require(len(occupied) == 24, "incomplete table")
    for (_, place, stamp, _, _), following in zip(accepts[:24], accepts[1:25], strict=True):
        require(visits[place, stamp] <= following[-1], "serial warmup")

    stream = iter(e for e in events[start:] if e[0] != "W")
    _, notice = next(stream)
    tag, turn, budget = next(stream)
    require(clock <= notice and tag == "T" and budget == 3 and notice+50*MS <= turn, "confirmation")
    require(all(visits[p, b] <= notice for _, p, b, _, _ in accepts[:25]), "warmup")
    last = turn
    for i, owner in enumerate(row["closed"]):
        tag, filled, demand, when = next(stream)
        expected = 1 if row["arm"] == "refill" else 2
        require((tag, filled, demand) == ("D", i, expected) and last <= when, "demand")
        if i == 0:
            # With no extraneous arrivals the confirmation of demand
            # occurs after the burst starts. This bounds the unknown
            # client time origin from above, without identifying it.
            latest_start = when
        tag, place, began, retired, count = next(stream)
        require(tag == "R" and [place, began] == accepts[owner+1][1:3], "wrong incumbent")
        require(when <= retired and count == i+2, "vacancy generation")
        if i < waiting:
            arrival, stored = next(stream), next(stream)
            require(arrival == accepts[25+i] and arrival[1] == place and arrival[4] >= retired,
                    "wrong replacement")
            require(stored == stores[25+i], "unregistered replacement")
            require(visits[place, arrival[2]] <= latest_start + row["stamps"][i][2],
                    "visit after client receipt")
            last = stored[-1]
        else:
            tag, slot, took, empty, retry = next(stream)
            require((tag, slot) == ("E", place) and retired <= took <= empty and retry == 0,
                    "expected unfilled vacancy")
    if row["arm"] == "refill":
        tag, filled, demand, when = next(stream)
        require((tag, filled, demand) == ("D", waiting, 0) and last <= when, "missing veto")
    # The recorded runs ended this turn without another accept.
    require(not list(stream), "extra action")


def review(root):
    projected = projection()
    failed = []
    for name in ("first", "reverse", "wide-first", "wide-reverse"):
        order = points(name.endswith("reverse"), name.startswith("wide-"))
        for row, point in zip(read(root/(name+".jsonl")), order, strict=True):
            if extra := audit(row, point, projected):
                failed.append((name, *point, extra))
    for row, arm in zip(read(root/"handover.jsonl"), ("refill", *FAULTS), strict=True):
        print(arm, handover(row, arm))
    cases = [(24, n, arm) for n in (1, 2) for arm in trace.ARMS]
    for row, point in zip(read(root/"trace.jsonl"), cases, strict=True):
        extra = audit(row, point, projected, True)
        turnover(row)
        if extra:
            failed.append(("trace", *point, extra))
    for row, arm in zip(read(root/"guard.jsonl"), ARMS, strict=True):
        require(row["sha256"] == PINS[arm] and row["client_ns"] > 0, "guard build or clock")
        extra = guard.surplus(row)
        require(extra+1 == projected[24, 1][arm], "guard disagreement")
        if extra:
            failed.append(("guard", 24, 1, arm, extra))
    return failed


if __name__ == "__main__":
    failures = review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for case in failures:
        print("EXTRA", *case)
    sys.exit(int(bool(failures)))
