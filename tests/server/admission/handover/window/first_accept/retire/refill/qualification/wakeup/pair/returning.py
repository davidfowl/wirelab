"""One owner writes again after the first of two complete new replies."""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import sys
from time import monotonic_ns as now, process_time_ns, sleep

from tests.server.admission.handover.window.watch.batch import run
from ..capture import require, WINDOW


def schedule():
    for block in (0, 1):
        names = ("wake", "pair")
        for name in names[::-1] if block else names:
            yield block, name


def wave(root, name, row):
    app = root/name/"examples/blood/probe"
    row.update(sha256=sha256(app.read_bytes()).hexdigest())
    with socket.socket() as pick:
        pick.bind(("127.0.0.1", 0))
        port = pick.getsockname()[1]
    os.sched_setaffinity(0, {1})
    with run.server([str(app), str(port), "0", "8"], port) as proc, ExitStack() as stack:
        os.sched_setaffinity(0, {0})
        clock = run.process_clock(proc.pid)
        sleep(run.SETTLE)

        def connect():
            c = run.Client(port)
            stack.callback(c.close)
            return c

        owners, newcomers = [], []
        for i in range(8):
            c = connect()
            run.keep(c.get())
            owners.append(c)
            if i < 2:
                sleep(.020)
        sleep(run.SETTLE)
        require(not any(c.closed() for c in owners), "early close")
        row.update(stamps=[], start=now())
        before, cpu = clock(), process_time_ns()
        for i in range(2):
            begin = now()
            c = connect()
            c.peer.sendall(run.GET)
            row["stamps"].append([begin, now(), None])
            newcomers.append(c)
        run.keep(newcomers[0].reply())
        row["stamps"][0][2] = now()
        c = owners[1]
        row["noticed"] = c.closed()
        require(not row["noticed"], "next owner already closed")
        row["attempt"] = now()
        c.peer.sendall(run.GET)
        row["sent"] = now()
        fields = c.reply()
        row.update(verified=now(), announced=fields.get("Connection", "").lower() == "close")
        run.keep(newcomers[1].reply())
        row["stamps"][1][2] = now()
        row.update(server_ns=clock()-before, client_ns=process_time_ns()-cpu)
        sleep(run.SETTLE)
        row["closed"] = [i for i, peer in enumerate(owners) if peer.closed()]
        live = [p for i, p in enumerate(owners) if i not in row["closed"]] + newcomers
        for peer in live:
            run.keep(peer.get())
        row.update(reused=len(live))
        require(proc.poll() is None, "listener exited")


def verify(row):
    a, b = row["stamps"]
    require(row["start"] <= a[0] < a[1] <= b[0] < b[1] <= a[2] <= row["attempt"]
            < row["sent"] <= row["verified"] <= b[2], "wrong return order")
    require(not row["noticed"] and row["closed"] == ([0, 1] if row["announced"] else [0, 2])
            and row["reused"] == 8, "unexpected displacement")
    require(min(row["server_ns"], row["client_ns"]) > 0, "missing clocks")
    return max(a[2]-a[0], b[2]-b[0], row["verified"]-row["attempt"]) < WINDOW


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin both CPUs")
    failed = False
    for block, name in schedule():
        result = dict(block=block, policy=name)
        try:
            wave(Path(sys.argv[1]).resolve(), name, result)
            failed |= not verify(result)
        except (OSError, ValueError, AssertionError) as error:
            result["error"] = repr(error)
            failed = True
        print(json.dumps(result), flush=True)
    sys.exit(int(failed))
