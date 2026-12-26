"""Join Blood worker and client schedules by peer port, without aligning clocks."""
import json
from pathlib import Path
import re
import sys
from typing import NamedTuple

from tests.library.idle_slots import IDLE_MS, LIMIT, SLOTS

CAPACITY = SLOTS["blood"]
NS = 1_000_000
INPUT = {"read", "buffered"}


class Event(NamedTuple):
    ns: int
    name: str
    value: int


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def events(lines, capacity=CAPACITY):
    """Logs can be interleaved. Require a unique order within each worker."""
    workers, peers, last = {}, {}, {}
    for line in lines:
        stamp, worker, name, value = line.split()
        event = Event(int(stamp), name, int(value))
        worker = int(worker)
        require(0 <= worker < capacity, "worker outside configured pool")
        require(last.get(worker, 0) < event.ns < 1 << 64, "ambiguous worker time")
        last[worker] = event.ns
        if name == "accept":
            require(worker not in workers and 0 < event.value <= 65535 and
                    event.value not in peers, "ambiguous accept")
            workers[worker] = event.value
            peers[event.value] = [event]
            continue
        require(worker in workers, "unknown worker")
        own = peers[workers[worker]]
        prev = own[-1]
        if name == "enter":
            require(prev.name == "accept" and event.value == 0, "invalid entry")
        elif name == "leave":
            require(prev.name != "accept" and event.value == 0, "invalid release")
            del workers[worker]
        elif name == "idle":
            require(prev.name in INPUT | {"enter"} and event.value == 0, "invalid idle")
        elif name == "selected":
            require(prev.name == "idle" and event.value == prev.ns, "selected active peer")
        elif name == "retire":
            require(prev.name == "selected" and event.value == prev.value, "stale retirement")
        else:
            require(name in INPUT and prev.name in INPUT | {"idle", "selected", "enter"}
                    and event.value > 0, "invalid first read")
        own.append(event)
    require(not workers, "missing release")
    return peers


def stamp(own, name):
    [ns] = [e.ns for e in own if e.name == name]
    return ns


def owners(peers, ns):
    """Count only connections known to be inside take_slot .. leave_slot."""
    active = {}
    for port, own in peers.items():
        prior = [e for e in own if e.ns <= ns]
        if prior and prior[-1].name not in {"accept", "leave"}:
            active[port] = prior[-1]
    return active


def ordered(trace, *keys):
    times = [trace[k] for k in keys]
    require(all(type(t) is int and t > 0 for t in times) and times == sorted(times),
            "invalid client order")


def verify(mode, trace, peers):
    """Only accept a negative control if the intended violation is visible."""
    require("failure" not in trace and trace["mode"] == mode and
            trace["control"] == (mode if mode in {"early", "extra"} else None),
            "failed or mislabeled capture")
    require(re.fullmatch("[0-9a-f]{64}", trace["sha256"]), "invalid digest")
    inputs = {port: [e for e in own if e.name in INPUT] for port, own in peers.items()}
    require(not inputs[trace["ready"]], "startup peer read a request")
    for own in peers.values():
        for event in own:
            if event.name == "selected":
                require((event.ns - event.value < IDLE_MS * NS) == (mode == "early"),
                        "unexpected selection age")
    retirements = [(port, e) for port, own in peers.items() for e in own if e.name == "retire"]
    entries = [e.ns for own in peers.values() for e in own if e.name == "enter"]
    peak = max(len(owners(peers, ns)) for ns in entries)
    if mode in {"idle", "early"}:
        ordered(trace, "sent", "start", "reply", "read", "attempt", "eof")
        require(trace["reply"] - trace["start"] < LIMIT * NS * 1000, "slow silent admission")
        held = set(trace["held"])
        require(len(trace["held"]) == len(held), "duplicate incumbent")
    else:
        live, writers, queued = map(trace.get, ("live", "writers", "queued"))
        first, second = writers
        require(len(live) == CAPACITY - 2 and len(queued) == 2 and
                len(set(live + writers + queued)) == CAPACITY + 2, "wrong pressure peers")
        held = {*live, second}
        require(trace["held"] == live + [second], "wrong surviving peers")
        incumbents = held | {first}
        # The store has read from both writers and all guards before the
        # first replacement. Check overlap without comparing client clocks.
        occupied = max(inputs[p][0].ns for p in incumbents)
        require(incumbents <= set(owners(peers, occupied)), "writers never overlapped")
        if mode == "extra":
            ninth = trace["extra"]
            require(not trace["releases"] and ninth in queued and inputs[ninth] and
                    occupied < inputs[ninth][0].ns and peak == CAPACITY + 1 and
                    set(owners(peers, inputs[ninth][0].ns)) == held | {first, ninth},
                    "missing ninth concurrent reader")
            return "rejected ninth owner with all eight incumbents present"
        ordered(trace, "release", "readable", "second")
        require(set(queued) == {trace["old"], trace["new"]}, "wrong queued ports")
    require(peak == CAPACITY and len(held) == CAPACITY - 1, "incorrect occupancy")
    old, new = trace["old"], trace["new"]
    require(len(held | {old, new}) == CAPACITY + 1 and inputs[old] and inputs[new],
            "missing replacement input")
    if mode in {"immediate", "delayed"}:
        require(occupied < stamp(peers[first], "leave") < stamp(peers[old], "enter") and
                set(owners(peers, inputs[old][0].ns)) == held | {old}, "first replacement")
        if mode == "immediate":
            a, b = trace["releases"]
            require(a == trace["release"] and trace["readable"] <= b <= trace["second"],
                    "second writer release")
            require(not retirements and stamp(peers[second], "leave") < stamp(peers[new], "enter")
                    and set(owners(peers, inputs[new][0].ns)) == {*live, old, new}
                    and min(len(inputs[old]), len(inputs[new])) >= 2, "overlap or lost reuse")
            return "two releases, both replacements reused"
    require(mode in {"idle", "early", "delayed"}, "unknown mode")
    [(retired, end)] = retirements
    require(retired == old and len(inputs[old]) == (1 if mode == "delayed" else 2)
            and inputs[old][-1].ns <= end.value, "wrong retired reader")
    active = owners(peers, end.ns)
    require(set(active) == held | {old} and all(active[p].name in INPUT for p in held),
            "retirement without seven active peers")
    require(end.ns <= stamp(peers[old], "leave") < stamp(peers[new], "enter")
            and set(owners(peers, inputs[new][0].ns)) == held | {new}, "slot succession")
    age = end.ns - end.value
    require((age < IDLE_MS * NS) == (mode == "early"), "unexpected retirement age")
    if mode == "delayed":
        require(trace["releases"] == [trace["release"]], "extra writer release")
        require(len(inputs[new]) >= 2, "second replacement never reused")
        gap = trace["second"] - trace["readable"]
        return f"sequential owners, worker idle {age/NS:.3f} ms, client gap {gap/NS:.3f} ms"
    return f"{'rejected early' if mode == 'early' else 'observed'} retirement after {age/NS:.3f} ms"


def replay(folder):
    builds = {}
    for mode in ("idle", "immediate", "delayed", "early", "extra"):
        trace = json.loads((folder / f"{mode}.json").read_text())
        capacity = CAPACITY + (mode == "extra")
        peers = events((folder / f"{mode}.log").read_text().splitlines(), capacity)
        print(mode, verify(mode, trace, peers))
        builds[mode] = trace["sha256"]
    require(builds["immediate"] == builds["delayed"] and len(set(builds.values())) == 4,
            "expected one common store and three other builds")


if __name__ == "__main__":
    replay(Path(sys.argv[1]) if sys.argv[1:] else Path(__file__).with_name("observations"))
