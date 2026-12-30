"""Check the worker handoff, preserving the distinction between exit and delivery."""
import json
from pathlib import Path
import re

from ..edge.account import TIMEOUT
from ..replay import require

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
                require(events[worker] == ["gracefully shutting down", "exiting", "exit"], "unclean exit")
                events[worker].append("retired")
        elif message in ("gracefully shutting down", "exiting", "exit"):
            require(pid in events, "unknown worker")
            events[pid].append(message)
    return workers, events


def validate(result):
    require("failure" not in result, "failed run")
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
        require(step["graceful"] is True and type(step["code"]) is int and step["code"] == 0, "worker exit")
        require(rows[i]["ready"] < step["held"] and rows[i+1]["ready"] < step["reload"], "readiness")
        require(step["exited"] <= rows[i]["stop"] and step["stopped"] == rows[i]["exit"], "early stop")
        require(step["reply"] < rows[i+1]["stop"], "successor already stopped")
    require(switches[0]["reply"] < switches[1]["held"], "overlapping trials")


def recordings():
    lines = []
    here = Path(__file__).parent
    for lang in ("dotnet", "blood", "rattle"):
        result = json.loads((here / (lang + ".json")).read_text())
        original = json.loads((here.parent / "edge" / (lang + ".json")).read_text())
        require(all(result[k] == original[k] for k in ("server", "builds", "nginx")), "wrong build")
        validate(result)
        for i, direction in enumerate(("promotion", "rollback")):
            lines.extend([f'trace "{lang} {direction}"', "  from scenario 1 seed 0",
                          "  observes " + ", ".join(MARKS), "  expect holds"])
            lines.extend(f"  {mark} {index}" for index, mark in enumerate(MARKS))
            lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    print(recordings(), end="")
