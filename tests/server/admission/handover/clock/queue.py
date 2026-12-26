"""Time a second queued client after an announced Blood handover (#300)."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from tempfile import TemporaryFile
from time import monotonic, sleep

from tests.library.idle_slots import Client, GET, IDLE_MS, LIMIT, SLOTS, admitted
from ..run import listener
from . import replay
from .replay import ordered, require


def trace(log):
    # Do not move the child's shared output offset. Ignore an unfinished line.
    data = os.pread(log.fileno(), 65536, 0).rpartition(b"\n")[0]
    workers, active = {}, {}
    for line in data.decode().splitlines():
        ns, slot, event, value = line.split()
        if event == "accept":
            active[slot] = int(value)
            workers[int(value)] = {"slot": int(slot)}
        workers[active[slot]][event] = (int(ns), int(value))
    return workers


def wait_for(log, ports, event):
    until = monotonic() + 2
    while monotonic() < until:
        workers = trace(log)
        if all(event in workers.get(port, {}) for port in ports):
            return workers
        sleep(.001)
    raise ValueError(f"missing {event} in probe")


def exercise(port, log, row):
    with ExitStack() as stack:
        def connect():
            client = Client(port)
            stack.callback(client.close)
            return client

        def answer():
            client = connect()
            require(client.get().get("Connection", "").lower() != "close", "premature announced close")
            return client

        # Only A needs to be old enough for its next reply to yield the slot.
        first = answer()
        sleep(IDLE_MS / 1000 + .01)
        others = [answer() for _ in range(SLOTS["blood"] - 1)]
        peers = [c.peer.getsockname()[1] for c in others]
        workers = wait_for(log, peers, "idle")
        row["idle_ns"] = [workers[p]["idle"][1] for p in peers]

        ninth = connect()
        ninth.peer.sendall(GET[:len(GET) // 2])
        a = first.peer.getsockname()[1]
        require(first.get().get("Connection", "").lower() == "close", "A did not announce close")
        first.close()
        nine = ninth.peer.getsockname()[1]
        workers = wait_for(log, [nine], "accept")
        require(workers[nine]["slot"] == workers[a]["slot"], "ninth client did not take A's slot")
        row["announced_ns"] = workers[a]["reply"][0]
        row["accepted_ns"] = workers[nine]["accept"][0]
        require(all("leave" not in workers[p] for p in peers), "idle slot lost before tenth client")

        # Measure through the verified reply, even when it misses the limit.
        timing = {}
        seconds = admitted(port, timing)
        row.update(duration_ms=seconds * 1000, start_ns=timing["start"], received_ns=timing["received"])
        workers = trace(log)
        slot = workers[timing["port"]]["slot"]
        [retired] = [workers[p] for p in peers if workers[p]["slot"] == slot]
        row["retired"] = {key: retired[key] for key in ("idle", "notice", "select", "probe", "retire")}
        require(max(row["idle_ns"]) <= row["announced_ns"] <= row["accepted_ns"] <= timing["start"]
                <= retired["retire"][0] <= timing["received"], "wrong handover order")
        require("leave" not in workers[nine], "partial request no longer occupied a slot")
        require(seconds < LIMIT, "tenth client missed admission target")


def observe(program, build, block):
    row = dict(block=block, build=build, limit_ms=LIMIT * 1000, duration_ms=None, passed=False)
    try:
        with TemporaryFile() as log, listener(str(program), output=log) as (_, port):
            exercise(port, log, row)
            row["passed"] = True
    except (AssertionError, KeyError, OSError, ValueError) as error:
        row["error"] = str(error) or type(error).__name__
    return row


def audit_queue(rows):
    """Replay both idle decisions and the separate tenth-client deadline."""
    order = ((0, "baseline"), (0, "trial"), (1, "trial"), (1, "baseline"))
    require(len(rows) == len(order), "expected four queue trials")
    decisions = {"baseline": [], "trial": []}
    passed = []
    previous = 0
    for row, point in zip(rows, order, strict=True):
        require(type(row["block"]) is int and (row["block"], row["build"]) == point, "queue trial order")
        require(row["limit_ms"] == LIMIT * 1000 == 1000, "changed admission target")
        peers, worker = row["idle_ns"], row["retired"]
        require(len(peers) == 7 and all(type(t) is int and t > previous for t in peers),
                "expected seven idle peers in a fresh trial")
        require(set(worker) == {"idle", "notice", "select", "probe", "retire"} and
                all(len(pair) == 2 and all(type(n) is int for n in pair) for pair in worker.values()),
                "missing or malformed retirement trace")
        mine = min(peers)
        require(worker["idle"][0] == worker["idle"][1] == worker["probe"][1] == worker["retire"][1] == mine,
                "different idle interval or not the oldest peer")
        # Only A hands over. Its release updates moved before #9 is accepted.
        notice, select = worker["notice"], worker["select"]
        require(notice[1] == select[1], "different moves during idle selection")
        start, end = row["start_ns"], row["received_ns"]
        ordered([max(peers), row["announced_ns"], notice[1], row["accepted_ns"], start,
                 notice[0], select[0], worker["probe"][0], worker["retire"][0], end])
        decisions[row["build"]].extend((mine, *event) for event in (notice, select))
        previous = end
        elapsed = (end - start) / 1_000_000_000
        ok = elapsed < LIMIT
        require(row["duration_ms"] == elapsed * 1000 and row["passed"] is ok, "wrong duration or verdict")
        require("error" not in row if ok else row.get("error") == "tenth client missed admission target",
                "wrong failure reason")
        passed.append(ok)

    for build, samples in decisions.items():
        limits = replay.check_times(samples, trial=build == "trial")
        for (mine, now, _), threshold in zip(samples, limits, strict=True):
            require(now - mine >= threshold, "retired before the applied threshold")
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("trial", type=Path)
    args = parser.parse_args()
    failed = False
    for block, builds in enumerate((("baseline", "trial"), ("trial", "baseline"))):
        for build in builds:
            result = observe(getattr(args, build).resolve(), build, block)
            print(json.dumps(result, separators=(",", ":")), flush=True)
            failed |= not result["passed"]
    raise SystemExit(int(failed))
