"""Capture the Date from each status on the actual native stores."""
import argparse
from contextlib import ExitStack
from email.utils import formatdate
import json
import os
from pathlib import Path
import socket
from time import sleep, time_ns

from tests.library.consumers import request, response
from bench.scale.rattle_watches.trial import run
from .trial import pins, plan, prior, require

SECOND = 1_000_000_000
METHODS = ((b"/control/links", 200, b"abc"), (b"/missing", 404, b""))
COUNT = 16


def live(binary):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    cmd = [str(binary), str(port), "8", "1024", "4"]
    with run.server(cmd, port) as proc, ExitStack() as stack:
        peers = []
        for _ in range(COUNT):
            peer = stack.enter_context(socket.create_connection(("127.0.0.1", port), timeout=4))
            peers.append((peer, stack.enter_context(peer.makefile("rb"))))
        rows = []
        for wave in range(3):
            if wave:
                # Begin the next wave after the epoch-second transition.
                sleep((SECOND - time_ns() % SECOND) / SECOND + .02)
            for i, (peer, reader) in enumerate(peers):
                for path, status, body in METHODS:
                    start = time_ns()
                    peer.sendall(request(b"GET", path))
                    headers = response(reader, status, body)
                    stop = time_ns()
                    rows.append([wave, i, status, start, stop, headers.get_all("Date")])
        require(proc.poll() is None, "early exit")
    return rows


def capture(path, folder):
    prior.clean()
    require(os.sched_getaffinity(0) == set(range(4)), "cores")
    bins = {arm: folder/arm for arm in ("plain", "cached")}
    pins.verify(bins)
    with path.open("x") as out:
        for arm, binary in bins.items():
            row = dict(arm=arm, sha256=pins.PINS[arm])
            try:
                row["samples"] = live(binary)
            except (AssertionError, OSError, RuntimeError, ValueError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=out, flush=True)
    pins.verify(bins)


def check(samples):
    plan = [(w, i, status) for w in range(3) for i in range(COUNT) for _, status, _ in METHODS]
    observed = set()
    for row, identity in zip(samples, plan, strict=True):
        wave, peer, status, start, stop, dates = row
        require((wave, peer, status) == identity, "order")
        require(0 < start <= stop <= start + 4*SECOND, "interval")
        require(isinstance(dates, list) and len(dates) == 1, "one date")
        require(dates[0] in {formatdate(t, usegmt=True)
                             for t in range(start//SECOND, stop//SECOND + 1)}, "wrong date")
        observed.add(dates[0])
    require(len(observed) >= 3, "clock coverage")
    return len(observed)


def replay(lines):
    for line, arm in zip(lines, ("plain", "cached"), strict=True):
        row = json.loads(line)
        require("failure" not in row, row.get("failure", "trial"))
        require((row["arm"], row["sha256"]) == (arm, pins.PINS[arm]), "pin")
        print(arm, len(row["samples"]), "replies", check(row["samples"]), "seconds")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    with plan():
        if args.capture:
            capture(args.path, args.capture.resolve())
        with args.path.open() as stream:
            replay(stream)
