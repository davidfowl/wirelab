"""Insert one quiet gap between barrier waves and observe actual poll expiries."""
import argparse
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import sleep
from unittest.mock import patch

from ..activation import capture as barrier
from ..idle_return import trace
from ..report import require
from ..room.eight.refund.parked.capture import pins

N = 4


def check(row, digest):
    require(row["hash"] == digest, "timer binary")
    leaders = row["leaders"]
    require(len(leaders) == 2 and all(type(i) is int and 0 <= i < N for i in leaders), "timer barrier")
    require(len(row["waits"]) == N, "timer roster")
    for waits, before in zip(row["waits"], row["before_second"], strict=True):
        require(waits and all(type(w) is list and len(w) == 2 and all(type(v) is int for v in w)
                              for w in waits), "wait fields")
        require(waits[0] == [-1, 1] and waits.count([500, 0]) == 1, "expected one expiry")
        expiry = waits.index([500, 0])
        require(type(before) is int and expiry < before < len(waits), "expiry before restart")
        require(all(w in ([-1, 1], [500, 1]) for w in waits[expiry + 1:] + waits[:expiry]), "wait result")
        require(expiry + 1 < len(waits) and waits[expiry + 1] == [-1, 1], "missing reentry")


def observe(app, folder):
    digest, = pins("Rattle", app)
    read = barrier.read_exact
    child = barrier.child
    pauses = 0
    observed = {}

    def gap(reader, count):
        nonlocal pauses
        data = read(reader, count)
        if data == b"/hold?0-3":
            pauses += 1
            sleep(1.25)
            # Before sending wave two, count completed waits only. The
            # last printed syscall can still be waiting for a result.
            for path in folder.glob("calls.*"):
                observed[path] = len(re.findall(r"^epoll_wait\(.*\)\s+= \d+ <", path.read_text(), re.M))
        return data

    def launch(cmd, port, **options):
        return child(["strace", "--kill-on-exit", "-qq", "-ff", "-T", "-o", str(folder / "calls"),
                      "-e", "trace=epoll_wait", *cmd], port, **options)

    with patch.object(barrier, "read_exact", gap), patch.object(barrier, "child", launch):
        leaders = barrier.held(app, N)
    require(pauses == 1 and pins("Rattle", app) == [digest], "missing gap or changed binary")
    waits = []
    before = []
    for path in sorted(folder.glob("calls.*")):
        if "epoll_wait(" in path.read_text():
            before.append(observed.get(path, 0))
            dest = folder / str(len(waits))
            dest.mkdir()
            path.rename(dest / "calls.worker")
            waits.append([event[1:] for event in trace.worker_events(dest)])
    return dict(hash=digest, leaders=leaders, waits=waits, before_second=before)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hold", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        result = observe(args.hold, Path(tmp))
    print(json.dumps(result), flush=True)
    check(result, result["hash"])
