"""Server CPU per GET for four ways to write Date, in rotated order. With one argument, report a saved run."""
import csv
import re
import sys
from email.utils import formatdate
from pathlib import Path
from statistics import median
from threading import Barrier, Thread
import socket
import time

from bench.library import process_clock
from comparison.boundary.run import PORTS
from tests.interop import server
from tests.library.consumers import request

ARMS = ("plain", "cached", "again", "direct")  # "again" is a copy of plain. Their gap is the noise.
SHAPES = {"one at a time": (1, 15360), "batches of 16": (16, 61440)}
LANES = 4
PER_CONNECTION = 96
STAMP = re.compile(rb"\r\n[Dd]ate: ([^\r]{29})\r\n")


def lane(port, depth, count, start, failures):
    try:
        ask = request(b"GET", b"/control/links", b"")
        start.wait(10)
        served, size = 0, None
        while served < count:
            # After 100 replies the server may ask a client to make room for others.
            with socket.create_connection(("127.0.0.1", port), 10) as peer:
                peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                for _ in range(PER_CONNECTION // depth):
                    before = int(time.time())
                    peer.sendall(ask * depth)
                    data = b""
                    while size is None or len(data) < size * depth:
                        part = peer.recv(1 << 16)
                        assert part, "server closed early"
                        data += part
                        if size is None and b"\r\n\r\nabc" in data:
                            size = data.index(b"\r\n\r\nabc") + 7
                    after = int(time.time())
                    allowed = {formatdate(t, usegmt=True).encode() for t in range(before, after + 1)}
                    stamps = STAMP.findall(data)
                    assert len(data) == size * depth and len(stamps) == depth, (len(data), size, len(stamps))
                    assert set(stamps) <= allowed, (stamps[0], allowed)
                    served += depth
    except BaseException as error:
        failures.append(repr(error))
        start.abort()


def trial(program, shape):
    depth, count = SHAPES[shape]
    port = PORTS["Rattle"]
    with server([str(program), str(port)], port) as proc:
        for warm in (True, False):
            failures, start = [], Barrier(LANES + 1)
            each = (count // 10 if warm else count) // LANES // PER_CONNECTION * PER_CONNECTION
            threads = [Thread(target=lane, args=(port, depth, each, start, failures)) for _ in range(LANES)]
            for thread in threads: thread.start()
            clock = process_clock(proc.pid)
            before = clock()
            start.wait(10)
            for thread in threads: thread.join()
            spent = clock() - before
            if failures: raise RuntimeError(failures)
        return spent / (each * LANES) / 1000


def report(path):
    runs = {}
    with open(path, newline="") as file:
        for row in csv.DictReader(file):
            runs.setdefault((row["shape"], row["round"]), {})[row["arm"]] = float(row["cpu_us"])
    for shape in SHAPES:
        rounds = [run for (name, _), run in runs.items() if name == shape and len(run) == len(ARMS)]
        print(shape, {arm: round(median(run[arm] for run in rounds), 2) for arm in ARMS})
        for arm in ARMS[1:]:
            change = sorted((run[arm] / run["plain"] - 1) * 100 for run in rounds)
            print(f"  {arm} against plain: {median(change):+.1f}% ({change[0]:+.1f} to {change[-1]:+.1f}), "
                  f"lower in {sum(value < 0 for value in change)} of {len(change)}")


if __name__ == "__main__":
    if len(sys.argv) == 2:
        report(sys.argv[1])
        sys.exit()
    folder, rounds, out = Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
    with open(out, "w", newline="") as file:
        rows = csv.writer(file, lineterminator="\n"); rows.writerow(["round", "position", "shape", "arm", "cpu_us"])
        for n in range(rounds):
            for shape in SHAPES:
                order = ARMS[n % 4:] + ARMS[:n % 4]
                if n // 4 % 2: order = order[::-1]
                for at, arm in enumerate(order):
                    rows.writerow([n, at, shape, arm, f"{trial(folder / arm, shape):.3f}"]); file.flush()
    report(out)
