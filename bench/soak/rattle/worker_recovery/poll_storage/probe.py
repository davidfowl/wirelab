"""Check actual event storage and quiet shutdown away from the timed runs."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import re
import select
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic_ns, sleep

from conformance.run import child, equal, HOST, TIMEOUT
from ..report import require
from ..room.eight.refund.parked import capture as credit

ARMS = ("both", "hot")
ROUNDS = 6
CAPACITY = credit.LARGEST


def command(app, port):
    return [str(app.resolve()), str(port), "2", str(CAPACITY)]


def available_port():
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def drain(proc):
    proc.stdin.close()
    equal(proc.wait(timeout=TIMEOUT), 0, "server exit")
    equal(proc.stdout.read(), b"stopped\n", "drain")


def quiet_stop(app):
    port = available_port()
    with child(command(app, port), port, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc, proc.stdin:
        with ExitStack() as stack:
            peers = [credit.connect(stack, port, proc) for _ in range(8)]
            for peer in peers:
                equal(credit.available(peer), CAPACITY, "quiet credit")
            sleep(.3)
            require(not select.select([p[0] for p in peers], [], [], 0)[0], "early close")
            # As in #338 keep all eight client write halves open until exit.
            start = monotonic_ns()
            drain(proc)
            elapsed = monotonic_ns() - start
            for _, reader in peers:
                equal(reader.read(1), b"", "quiet EOF")
            return elapsed


def reduce_waits(lines):
    # Local tokens in order of first use, with no address or descriptor
    # in the result. Raw strace distinguishes a reused record across
    # events even when the kernel returned a timeout and no event data.
    slots = {}
    events = []
    for line in lines:
        if line.startswith("epoll_wait("):
            match = re.fullmatch(r"epoll_wait\([^,]+, (0x[0-9a-f]+), 0x1, (\w+)\)\s+= (\w+) <[.\d]+>", line)
            require(match is not None, "unrecognized wait")
            token, timeout, result = match.groups()
            timeout = int(timeout, 0) & 0xffffffff
            events.append([slots.setdefault(token, len(slots)), -1 if timeout == 0xffffffff else timeout,
                           int(result, 0)])
        elif line.startswith("madvise("):
            match = re.fullmatch(r"madvise\([^,]+, (\d+), MADV_(NO)?HUGEPAGE\)\s+= 0 <[.\d]+>", line)
            if match:
                length, plain = match.groups()
                events.append(["nh" if plain else "hg", int(length)])
        elif line.startswith("munmap("):
            match = re.fullmatch(r"munmap\([^,]+, (\d+)\)\s+= 0 <[.\d]+>", line)
            if match:
                events.append(["unmap", int(match[1])])
    return events


def probe(app, folder):
    port = available_port()
    cmd = ["strace", "--kill-on-exit", "-qq", "-ff", "-T", "-o", str(folder / "calls"),
           "-e", "trace=epoll_wait,madvise,munmap", "-e", "raw=epoll_wait", *command(app, port)]
    with child(cmd, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc, proc.stdin:
        with ExitStack() as stack:
            peer = credit.connect(stack, port, proc)
            for _ in range(ROUNDS):
                equal(credit.available(peer), CAPACITY, "credit")
                sleep(.85)
            peer[0].shutdown(socket.SHUT_WR)
            equal(peer[1].read(1), b"", "EOF")
        drain(proc)
    return [reduce_waits(path.read_text().splitlines()) for path in sorted(folder.glob("calls.*"))
            if "epoll_wait(" in path.read_text()]


def worker(events, persistent):
    armed = False
    expired = False
    count = 0
    waits = []
    for event in events:
        if event[0] in ("unmap", "nh", "hg"):
            require(len(event) == 2 and type(event[1]) is int and event[1] > 0, "mapping call")
            continue
        slot, timeout, result = event
        require(all(type(n) is int for n in event) and
                (timeout, result) in ((-1, 1), (500, 1), (500, 0)), "poll result")
        require(not expired or timeout == -1, "repeated timer")
        armed |= timeout == 500
        require(slot == int(persistent and armed), "poll record")
        expired = result == 0
        count += expired
        waits.append(event)
    require(waits and waits[0] == [0, -1, 1] and not expired, "poll endpoints")
    return count


def check(row, arm, digest):
    require(row["arm"] == arm and row["sha256"] == digest, "trace build")
    require(type(row["stop_ns"]) is int and 0 < row["stop_ns"] < 1_000_000_000, "half grace")
    require(len(row["workers"]) == 2, "poll workers")
    expiries = [worker(events, arm == "hot") for events in row["workers"]]
    require(sum(expiries) >= ROUNDS, "too few expiries")
    return expiries


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stack", type=Path)
    parser.add_argument("record", type=Path)
    args = parser.parse_args()
    rows = []
    for arm, app in zip(ARMS, (args.stack, args.record), strict=True):
        digest, = credit.pins("Rattle", app)
        elapsed = quiet_stop(app)
        with TemporaryDirectory() as root:
            logs = probe(app, Path(root))
        require(credit.pins("Rattle", app) == [digest], "changed binary")
        row = dict(arm=arm, sha256=digest, stop_ns=elapsed, workers=logs)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        rows.append(row)
    for row in rows:
        check(row, row["arm"], row["sha256"])
