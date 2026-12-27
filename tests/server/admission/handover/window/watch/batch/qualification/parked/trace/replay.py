"""Join watcher admissions to original client ports and preserve missing evidence."""
from collections import Counter
from pathlib import Path
import gzip
import json
import sys

from tests.server.admission.handover.clock.replay import ordered, require
from tests.server.admission.handover.window.gap.identity.replay import clients
from tests.server.admission.handover.window.watch.boundary import MS, thresholds
from tests.server.admission.handover.window.watch.replay import check_cost
from .capture import CASES, WAVES, cost

NEXT = {
    "connect": ("send",), "send": ("queued", "lost"),
    "queued": ("reply", "announced", "lost"), "reply": ("sleep",),
    "sleep": ("wake",), "wake": ("send", "noticed"),
}

HERE = Path(__file__).parent


def watcher(events, decisions):
    active, admitted, retired = {}, {}, {}
    previous = 1
    for kind, place, began, *values in events:
        require(0 <= place < 8, "bad slot")
        if kind == "A":
            port, stamp = values
            ordered([previous, began, stamp])
            require(0 < port <= 65535 and port not in admitted, "ambiguous source port")
            active[place] = (began, port)
            admitted[port] = stamp
        else:
            require(kind in ("R", "S") and place in active, "no admission")
            start, port = active[place]
            require(start == began, "stale slot identity")
            since, moved, due, turn, before, stamp = values
            ordered([began, since, turn, before, stamp])
            ordered([previous, before])
            require(0 <= moved <= before and 50 * MS <= due <= turn, "clock disagreement")
            decisions.append((since, turn, moved))
            if kind == "R":
                retired[port] = before, stamp
                del active[place]
        previous = stamp
    return admitted, retired


def crossing(retired, due, send, queued):
    if retired is None:
        return "no retirement recorded"
    before, after = retired
    if after < due:
        return "retired before target"
    if due < before and after < send:
        return "late attempt after retirement"
    if queued is not None and queued < before:
        return "client write returned before final poll"
    return "overlap unresolved"


def single(row, admitted, retired):
    clients(row)
    require((row["delay_ms"], row["hold_ms"]) == WAVES[row["case"]], "wrong wave")
    if row["hold_ms"]:
        ordered([row["target_ns"], row["awake_ns"], row["awake_ns"] + row["hold_ms"] * MS, row["reuse_send_ns"]])
    ports = row["ports"]
    require(len(set(ports)) == len(ports) == 10 and len(admitted) == 11, "missing wave peer")
    ends = [*row["initial"], row["resume_ns"], row["received_ns"]]
    for port, start, end in zip(ports, row["starts"], ends, strict=True):
        ordered([start, admitted[port], end])
    require(row["waiter_ok"], "waiter missed one second")
    if "reuse_reply_ns" in row:
        require(not retired, "retired a returning peer")
        return "announced on return"
    require(set(retired) == {ports[1]}, "wrong peer retired")
    slots = {event[3]: event[1] for event in row["events"] if event[0] == "A"}
    require(slots[ports[1]] == slots[ports[-1]], "replacement used another place")
    require(retired[ports[1]][1] <= admitted[ports[-1]], "replacement before retirement")
    return crossing(retired[ports[1]], row["target_ns"], row["reuse_send_ns"], row.get("reuse_sent_ns"))


def repeated(row, admitted, retired):
    if row["case"] == "cost":
        check_cost(row)
    else:
        require(row["error"] == cost.violation("crowded", row), "incorrect crowded verdict")
    require(row["passed"] is (row["error"] is None), "wrong verdict")
    # Each stream must finish even if its owner subsequently reconnects.
    # A timed client can wake after the stop time. A fixed-count client
    # stops at its last verified reply, without sleeping after it.
    terminals = {"announced", "noticed", "lost"}
    terminals.add("reply" if row["case"] == "cost" else "wake")
    ports, observations = set(), []
    counts = Counter()
    for port, events in row["clients"]:
        require(port not in ports, "duplicate client port")
        ports.add(port)
        ordered([t for _, t, *_ in events])
        require(events[0][0] == "connect", "missing connect")
        require(events[-1][0] in terminals, "unfinished connection")
        counts["held_at_limit"] += int(events[-1][0] == "reply")
        for current, following in zip(events, events[1:]):
            require(following[0] in NEXT.get(current[0], ()), "missing client event")
        if port in admitted:
            ordered([events[0][1], admitted[port]])
        replied = False
        for i, (event, stamp, *_) in enumerate(events):
            if event in ("reply", "announced"):
                ordered([admitted[port], stamp])
                counts[event] += 1
                replied = True
            if event == "noticed" or (event == "lost" and replied):
                width = 2 if event == "noticed" else (3 if events[i-1][0] == "send" else 4)
                (_, start, delay), (_, wake), *writes = events[i-width:i]
                due = start + delay
                attempted = writes[0][1] if writes else wake
                queued = writes[1][1] if len(writes) == 2 else None
                observations.append((event, crossing(retired.get(port), due, attempted, queued), wake - due))
                counts[event] += 1
            elif event == "lost":
                counts["lost_new"] += 1
    if row["case"] == "cost":
        require(counts["held_at_limit"] + row["last_announced"] == len(row["done"]),
                "unaccounted final reply")
    require(ports.issubset(admitted) and len(admitted) == len(ports) + 1, "wrong accepted set")
    for key in ("lost_new", "lost", "noticed", "announced"):
        require(counts[key] == row[key], f"wrong {key} count")
    require(counts["reply"] + counts["announced"] == sum(row["done"]), "missing replies")
    return observations


def review(rows):
    hashes, decisions, outcomes = set(), [], []
    for row, case in zip(rows, CASES, strict=True):
        require(row["case"] == case, "wrong order")
        hashes.add(row["sha256"])
        admitted, retired = watcher(row["events"], decisions)
        outcome = single(row, admitted, retired) if case in WAVES else repeated(row, admitted, retired)
        outcomes.append(outcome)
        print(case, len(admitted), "admissions", len(retired), "forced", outcome)
    require(len(hashes) == 1 and len(bytes.fromhex(hashes.pop())) == 32, "changed build")
    for stamps, line in zip(decisions, thresholds(decisions), strict=True):
        require(line.split()[2] == "true", f"ineligible peer {stamps}")
    print(len(decisions), "native decisions agreed with Lean")
    return outcomes


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "diagnostic.jsonl.gz"
    with gzip.open(path, "rt") as src:
        rows = [json.loads(line) for line in src]
    outcomes = review(rows)
    require(outcomes[1:3] == ["late attempt after retirement", "retired before target"],
            "wrong negative controls")
    raise SystemExit(int(any(row["passed"] != (row["case"] not in ("paused", "planned")) for row in rows)))
