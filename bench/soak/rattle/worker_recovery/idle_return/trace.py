"""Observe one worker waiting through two quiet gaps on a reused socket."""
import argparse
import json
import re
import tempfile
import socket
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path

from ..last_growth import sizes
from ..room.eight.refund.parked import capture as credit
from conformance.run import child, equal, HOST, TIMEOUT
from ..report import require
from .compare import ARMS, HERE, PINS


def record(binary, folder):
    payload = sizes.DATA[:sizes.LIMIT]
    checksum = sizes.run.checksum(payload)
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    command = ["strace", "--kill-on-exit", "-qq", "-ff", "-T", "-o", str(folder / "calls"),
               "-e", "trace=epoll_wait,epoll_pwait,munmap,madvise",
               str(binary.resolve()), str(port), "1", str(sizes.LIMIT)]
    with child(command, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc, proc.stdin:
        with ExitStack() as stack:
            peer = credit.connect(stack, port, proc)
            sizes.send(peer, None, 0, sizes.LIMIT, 0, checksum)
            time.sleep(1.25)
            equal(credit.available(peer), sizes.LIMIT, "after first wait")
            time.sleep(1.25)
            equal(credit.available(peer), sizes.LIMIT, "after second wait")
            peer[0].shutdown(socket.SHUT_WR)
            equal(peer[1].read(1), b"", "EOF")
        proc.stdin.close()
        equal(proc.wait(timeout=TIMEOUT), 0, "exit")
        equal(proc.stdout.read(), b"stopped\n", "drain")


# Keep syscall outcomes and requested spans, no addresses or descriptors.
def worker_events(folder):
    logs = [file.read_text().splitlines() for file in folder.glob("calls.*")]
    worker, = [lines for lines in logs if any(line.startswith("epoll_wait(") for line in lines)]
    events = []
    for line in worker:
        if line.startswith("epoll_wait("):
            match = re.search(r", 1, (-?\d+)\)\s+= (\d+) <", line)
            require(match is not None, "unknown wait result")
            timeout, result = map(int, match.groups())
            events.append(["wait", timeout, result])
        elif line.startswith("munmap(") or "MADV_DONTNEED" in line:
            match = re.match(r"(munmap|madvise)\([^,]+, (\d+)(?:, MADV_DONTNEED)?\)\s+= 0 <", line)
            require(match is not None, "unexpected memory call")
            events.append([match[1], int(match[2])])
    return events


def check(events, idle, *, expect_reclaim=True):
    waits = []
    releases = []
    for event in events:
        if event[0] == "wait":
            _, timeout, result = event
            require((timeout, result) in ((-1, 1), (500, 1), (500, 0)), "wait outcome")
            if waits and waits[-1][1] == 0:
                require(timeout == -1, "repeated timer")
            if result == 0:
                releases.append([])
            waits.append((timeout, result))
        else:
            name, size = event
            require(name in ("munmap", "madvise") and size > 0, "memory event")
            if waits and waits[-1][1] == 0:
                if name == "madvise":
                    continue
                releases[-1].append(size)
    require(waits[0] == (-1, 1) and waits[-1][1] == 1, "wait endpoints")
    if idle:
        require(len(releases) == 2, "two quiet intervals")
        if expect_reclaim:
            require(any(n >= sizes.LIMIT for n in releases[0]), "no large span after timeout")
    else:
        require(all(wait == (-1, 1) for wait in waits), "timer in ordinary server")
    return releases


def capture(apps):
    for arm, binary in zip(ARMS, apps, strict=True):
        digest, = credit.pins("Rattle", binary)
        with tempfile.TemporaryDirectory() as tmp:
            record(binary, Path(tmp))
            events = worker_events(Path(tmp))
        equal(credit.pins("Rattle", binary), [digest], "changed build")
        print(json.dumps(dict(arm=arm, sha256=digest, events=events), separators=(",", ":")), flush=True)
        check(events, arm == "idle")


def verify(path):
    with path.open() as source:
        for arm, row in zip(ARMS, map(json.loads, source), strict=True):
            equal(row["arm"], arm, "trace order")
            if path.resolve() == (HERE / "events.jsonl").resolve():
                equal(row["sha256"], PINS[arm], "trace digest")
            print(arm, check(row["events"], arm == "idle"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--capture", nargs=2, type=Path, metavar=("ORDINARY", "IDLE"))
    mode.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.capture:
        capture(args.capture)
    else:
        verify(args.replay)
