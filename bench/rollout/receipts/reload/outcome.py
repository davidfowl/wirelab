"""Check the worker handoff, preserving the distinction between exit and delivery."""
import argparse
import json
from pathlib import Path
import re

from ..edge.account import TIMEOUT
from ..replay import require

GRACEFUL = ["gracefully shutting down", "exiting", "exit", "retired"]
MARKS = ("held", "reload", "fresh", "released", "exited", "stopped")
TIMES = ("held", "reload", "idle", "fresh", "released", "exited", "stopped", "reply")


def notices(text, master):
    """Only complete notice lines from our private nginx may authorize retirement."""
    workers, events = [], {}
    for line in text.splitlines(keepends=True):
        if not line.endswith("\n"):
            continue
        match = re.search(r"\[(\w+)\] (\d+)#\d+: (.*)", line)
        if not match:
            continue
        level, pid, message = match.groups()
        require(level not in ("alert", "emerg", "crit", "error"), "nginx error")
        if level != "notice":
            continue
        if re.match(r"signal [0-9]+ \(SIG(?:INT|TERM)\) received", message):
            raise ValueError("fast termination during reload")
        if int(pid) == master:
            spawn = re.fullmatch(r"start worker process (\d+)", message)
            if spawn:
                worker = spawn[1]
                require(worker not in events, "reused worker ID")
                workers.append(worker)
                events[worker] = []
            exit_code = re.fullmatch(r"worker process (\d+) exited with code (\d+)", message)
            if exit_code:
                worker, code = exit_code.groups()
                require(worker in events and code == "0", "unsuccessful worker exit")
                require(events[worker] == GRACEFUL[:-1], "unclean exit")
                events[worker].append("retired")
        elif message in GRACEFUL[:-1]:
            require(pid in events, "unknown worker")
            events[pid].append(message)
    return workers, events


def retired(workers, events, index, width):
    """Return the outgoing PIDs reaped cleanly while a full successor generation is live."""
    require(index in (0, 1) and width in (1, 2), "unexpected reload or worker count")
    first = index * width
    successor = first + width
    require(successor <= len(workers) <= successor + width, "unexpected worker generation")
    require(len(set(workers)) == len(workers) and set(workers) == set(events), "inconsistent worker IDs")
    require(all(events[pid] == GRACEFUL for pid in workers[:first]), "prior generation still active")
    require(all(not events[pid] for pid in workers[successor:]), "successor exiting")
    done = set()
    for pid in workers[first:successor]:
        stages = events[pid]
        require(stages == GRACEFUL[:len(stages)], "unexpected worker exit sequence")
        if stages == GRACEFUL:
            done.add(pid)
    return done if len(workers) == successor + width else set()


def validate(result):
    require("failure" not in result, "failed run")
    width = result.get("workers", 1)  # #467 recorded only the single-worker case.
    require(type(width) is int and width in (1, 2), "unexpected worker count")
    rows, switches = result["rows"], result["switches"]
    require(len(rows) == 3 and len(switches) == 2, "incomplete round trip")
    require(result["connections"] == 6 and result["attempts"] == 8, "edge attempts")
    for i, row in enumerate(rows):
        require(row["version"] == "ono"[i] and row["drained"] is True, "origin outcome")
        require(row["calls"] == (3, 5, 3)[i] and row["posts"] == ([1], [2], [])[i], "application receipts")
        require(0 <= row["ready"] < row["stop"] <= row["exit"] <= row["stop"] + TIMEOUT * 1_000_000,
                "origin lifetime")
    for i, step in enumerate(switches):
        times = [step[key] for key in TIMES]
        require(all(type(n) is int for n in times) and all(a < b for a, b in zip(times, times[1:])),
                "switch event order")
        if width == 2:
            first = step.get("first")
            require(type(first) is int and step["reload"] < first < step["fresh"], "first exit order")
            slots = step.get("first_worker"), step.get("upload_worker")
            require(all(type(n) is int for n in slots) and set(slots) == {0, 1}, "wrong upload worker")
        else:
            require(not {"first", "first_worker", "upload_worker"}.intersection(step), "mixed worker counts")
        require(step["graceful"] is True and type(step["code"]) is int and step["code"] == 0, "worker exit")
        require(rows[i]["ready"] < step["held"] and rows[i+1]["ready"] < step["reload"], "readiness")
        require(step["exited"] <= rows[i]["stop"] and step["stopped"] == rows[i]["exit"], "early stop")
        require(step["reply"] < rows[i+1]["stop"], "successor already stopped")
    require(switches[0]["reply"] < switches[1]["held"], "overlapping trials")


def recordings(width=1):
    lines = []
    here = Path(__file__).parent
    folder = here if width == 1 else here / "workers"
    marks = MARKS if width == 1 else ("held", "reload", "first", "fresh", "released", "exited", "stopped")
    for lang in ("dotnet", "blood", "rattle"):
        result = json.loads((folder / (lang + ".json")).read_text())
        require(result.get("workers", 1) == width, "unexpected worker count")
        original = json.loads((here.parent / "edge" / (lang + ".json")).read_text())
        require(all(result[k] == original[k] for k in ("server", "builds", "nginx")), "wrong build")
        validate(result)
        for i, direction in enumerate(("promotion", "rollback")):
            order = sorted(marks, key=result["switches"][i].__getitem__)
            lines.extend([f'trace "{lang} {direction}"', "  from scenario 1 seed 0",
                          "  observes " + ", ".join(marks), "  expect holds"])
            lines.extend(f"  {mark} {index}" for index, mark in enumerate(order))
            lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, choices=(1, 2), default=1)
    print(recordings(parser.parse_args().workers), end="")
