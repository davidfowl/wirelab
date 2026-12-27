"""Trace one blocked handler at a time, away from the timed listener."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import re
from select import select
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import sleep, time_ns

from ..activation.capture import HOST, TIMEOUT, child, connect, equal, fields, line, read_exact, run
from ..report import require
from ..room.eight.refund.parked.capture import pins
from .capture import GATES

N = 4
MARKERS = [b"/hold?%d" % i for i in range(N)]


def leaders(roles):
    require(len(roles) == N and all(x in ("last", "wait") for x in roles), "role")
    require(roles.count("last") == 1, "expected one leader")


def first_polls(calls):
    # First poll entry for each thread, plus the read carrying its
    # marker. Neither a timer nor an extra request should be involved.
    def stamp(record):
        seconds, fraction = record.split(" ", 1)[0].split(".")
        require(len(fraction) == 6, "strace clock")
        return int(seconds) * 1_000_000 + int(fraction)

    rows = []
    for path in calls:
        lines = path.read_text().splitlines()
        waits = [i for i, s in enumerate(lines) if " epoll_wait(" in s]
        if not waits:
            continue
        marker, = [i for i, s in enumerate(lines) if "GET /hold?" in s]
        request = re.search(r"GET /hold\?(\d+) HTTP", lines[marker])
        require(request and waits[0] < marker and ", -1) = 1" in lines[waits[0]], "first poll")
        rows.append([int(request[1]), stamp(lines[waits[0]]), stamp(lines[marker])])
    return sorted(rows)


def check(row, arm, digest):
    require((row["arm"], row["sha256"]) == (arm, digest) and arm in GATES, "barrier identity")
    leaders(row["roles"])
    cuts, threads = row["connect_us"], row["threads"]
    previous = 0
    for i, start, (marker, poll, read) in zip(range(N), cuts, threads, strict=True):
        require(all(type(x) is int for x in (start, marker, poll, read)), "trace integers")
        require(i == marker and 0 < poll < read and previous < start <= read, "trace order")
        previous = read
    counts = [sum(t[1] < start for t in threads) for start in cuts]
    require(counts == ([2, 3, 4, 4] if arm == "port" else [2, 2, 3, 4]), "first polls")
    return counts


def observe(arm, app, folder):
    digest, = pins("Rattle", app)
    with socket.socket() as s:
        s.bind((HOST, 0))
        port = s.getsockname()[1]
    cmd = ["strace", "--kill-on-exit", "-ff", "-ttt", "-qq", "-o", str(folder / "calls"),
           "-e", "trace=epoll_wait,read,readv,recvfrom,recvmsg",
           str(app.resolve()), str(port), str(N), str(run.BUDGET)]
    peers, cuts, roles = [], [], []
    with child(cmd, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc, proc.stdin:
        with ExitStack() as stack:
            for marker in MARKERS:
                if peers:
                    require(not select([s for s, _ in peers], [], [], .2)[0], "early reply")
                else:
                    sleep(.5)
                cuts.append(time_ns() // 1000)
                peer = connect(stack, port, proc)
                peers.append(peer)
                peer[0].sendall(b"GET " + marker + b" HTTP/1.1\r\nHost: a\r\n\r\n")
            for marker, (sock, reader) in zip(MARKERS, peers, strict=True):
                equal(line(reader)[:13], b"HTTP/1.1 200 ", "held status")
                headers = fields(reader)
                equal(headers.get(b"transfer-encoding"), None, "coding")
                equal(headers[b"content-length"], [str(4 + len(marker)).encode()], "size")
                roles.append(read_exact(reader, 4).decode("ascii"))
                equal(read_exact(reader, len(marker)), marker, "body")
                sock.shutdown(socket.SHUT_WR)
                equal(reader.read(1), b"", "EOF")
        proc.stdin.close()
        equal(proc.wait(timeout=TIMEOUT), 0, "exit")
        equal(proc.stdout.read(), b"stopped\n", "stop")
    require(pins("Rattle", app) == [digest], "changed adapter")
    return dict(arm=arm, sha256=digest, connect_us=cuts, roles=roles,
                threads=first_polls(folder.glob("calls.*")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    for arm in GATES:
        with TemporaryDirectory() as root:
            row = observe(arm, args.folder / f"{arm}_hold", Path(root))
            print(json.dumps(row), flush=True)
            check(row, arm, row["sha256"])
