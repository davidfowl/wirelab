"""One ordinary queued GET. Check each surviving owner after the clocks stop."""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryFile
from time import monotonic_ns as now, process_time_ns, sleep
from unittest.mock import patch

from tests.server.admission.handover import run as driver
from ..eligibility.capture import MS, require, run


def schedule(reverse, trace, refill=False):
    names = ["refill"] if refill else ["stock", "safe"]
    for slots, returning in [(8, True), (9, True), (10, True), (8, False)]:
        for name in names[::-1] if reverse else names:
            yield slots, returning, name + ("_trace" if trace else "")


def exercise(row, port, proc, stack):
    slots = row["slots"]
    clients = []

    def connect():
        c = run.Client(port)
        stack.callback(c.close)
        clients.append(c.peer.getsockname()[1])
        return c

    cpu = run.process_clock(proc.pid)
    owners = []
    for _ in range(slots):
        owners.append(connect())
        run.keep(owners[-1].get())
    sleep(.020)
    for i, owner in enumerate(owners):
        run.keep(owner.get())
        if not i:
            row["oldest"] = now()
            sleep(.010)
    row["pss"] = [run.memory(proc.pid, "smaps_rollup", "Pss")]
    require(not any(c.closed() for c in owners), "premature loss")
    before, client = cpu(), process_time_ns()
    row["start"] = now()
    waiting = connect()
    waiting.peer.sendall(run.GET)
    row["sent"] = now()
    if row["returning"]:
        target = row["oldest"]+120*MS
        sleep(max(0, target-now())/1e9)
        row["awake"] = now()
        require(not owners[0].closed(), "closed before return")
        row["attempt"] = now()
        owners[0].peer.sendall(run.GET)
        row["put"] = now()
        fields = owners[0].reply()
        row["verified"] = now()
        row["announced"] = fields.get("Connection", "").lower() == "close"
    run.keep(waiting.reply())
    row.update(end=now(), server_ns=cpu()-before, client_ns=process_time_ns()-client)
    sleep(run.SETTLE)
    row["closed"] = [i for i, c in enumerate(owners) if c.closed()]
    row["pss"].append(run.memory(proc.pid, "smaps_rollup", "Pss"))
    live = [c for i, c in enumerate(owners) if i not in row["closed"]] + [waiting]
    for c in live:
        run.keep(c.get())
    row["reused"] = len(live)
    require(proc.poll() is None, "listener exited")
    return clients


def trial(root, point):
    slots, returning, arm = point
    binary = root/arm/"examples/blood/probe"
    digest = sha256(binary.read_bytes()).hexdigest()
    row = dict(slots=slots, returning=returning, arm=arm, sha256=digest)
    clients = []
    os.sched_setaffinity(0, {1})
    with TemporaryFile() as out, patch.dict(driver.FULL, {"probe": ["0", str(slots)]}, clear=True):
        try:
            with driver.listener(str(binary), output=out) as (proc, port), ExitStack() as stack:
                require(proc.args[2:] == ["0", str(slots)], "wrong connection limit")
                os.sched_setaffinity(0, {0})
                clients = exercise(row, port, proc, stack)
        except (ValueError, AssertionError, OSError) as error:
            row["error"] = repr(error)
        if arm.endswith("_trace"):
            out.seek(0)
            events = [[tag, *map(int, values)] for tag, *values in (line.decode().split() for line in out)]
            for event in events:
                if event[0] == "A":
                    event[3] = clients.index(event[3]) if event[3] in clients else -1
            row["events"] = events
    require(digest == sha256(binary.read_bytes()).hexdigest(), "changed binary")
    return row


def problems(row):
    if "error" in row:
        return [row["error"]]
    issues = []
    if row["end"]-row["start"] >= run.WINDOW:
        issues.append("late waiter")
    if row["returning"]:
        if row["sent"] > row["oldest"]+120*MS:
            issues.append("late setup")
        if row["verified"]-row["attempt"] >= run.WINDOW:
            issues.append("late owner")
    expected = [1] if row["returning"] and not row["announced"] else [0]
    if row["closed"] != expected or row["reused"] != row["slots"]:
        issues.append("displacement or reuse")
    return issues


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0 and 1")
    _, where, mode = sys.argv
    refill = mode.startswith("refill-")
    mode = mode.removeprefix("refill-")
    require(mode in ("trace", "trace-reverse", "plain", "plain-reverse"), "wrong series")
    failed = False
    for point in schedule(mode.endswith("-reverse"), mode.startswith("trace"), refill):
        result = trial(Path(where).resolve(), point)
        print(json.dumps(result, separators=(",", ":")), flush=True)
        failed |= bool(problems(result))
    sys.exit(int(failed))
