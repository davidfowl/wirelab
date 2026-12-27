"""Replay the parked upload schedule, retaining native visit boundaries."""
import argparse
import json
from pathlib import Path
import socket
import subprocess
import tempfile
from time import sleep
from unittest.mock import patch

from .. import capture as credit

HERE = Path(__file__).parent
ARMS = ("early", "defer")


def plan(reverse, wait=False):
    for workers in ((4,) if wait else (4, 1)):
        for first in (reversed(credit.SIZES) if reverse else credit.SIZES):
            for arm in (ARMS if first == "fixed" else reversed(ARMS)):
                yield arm, workers, first


def trial(app, workers, first, wait):
    available = credit.available
    readings = 0

    def hold(peer):
        nonlocal readings
        free = available(peer)
        readings += 1
        if readings == 4:
            sleep(.15)
        return free

    with socket.socket() as sock:
        sock.bind((credit.HOST, 0))
        port = sock.getsockname()[1]
    command = [str(app.resolve()), str(port), str(workers), str(credit.CAPACITY)]
    with tempfile.TemporaryFile() as trace:
        with credit.child(command, port, stdin=subprocess.PIPE, stdout=trace) as proc, proc.stdin:
            if wait:
                with patch.object(credit, "available", hold):
                    row = credit.sequence(port, proc, first)
            else:
                row = credit.sequence(port, proc, first)
            proc.stdin.close()
            credit.equal(proc.wait(timeout=credit.TIMEOUT), 0, "server exit")
        trace.seek(0)
        lines = trace.read().decode("ascii").splitlines()
    credit.equal(lines.pop(), "stopped", "drain")
    return dict(name="Rattle", workers=workers, visits=lines, drained=True, **row)


def run(paths, reverse, wait):
    pins = {arm: credit.pins("Rattle", app) for arm, app in paths.items()}
    if pins["early"] == pins["defer"]:
        raise ValueError("same binary")
    for arm, workers, first in plan(reverse, wait):
        row = trial(paths[arm], workers, first, wait)
        if wait:
            row["pause_ms"] = 150
        print(json.dumps(dict(arm=arm, hashes=pins[arm], **row), separators=(",", ":")), flush=True)
        credit.check(row)
        credit.equal(credit.pins("Rattle", paths[arm]), pins[arm], "adapter changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arm in ARMS:
        parser.add_argument(arm, type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--wait", action="store_true")
    args = parser.parse_args()
    run({arm: vars(args)[arm] for arm in ARMS}, args.reverse, args.wait)
