"""Measure Rattle's parked sockets separately from requests held on workers."""
import argparse
from contextlib import ExitStack
import csv
from http.client import HTTPResponse
from pathlib import Path
import resource
import socket
import statistics
import subprocess
import time

from bench.connection_ceiling.run import COUNTS, SHAPES, request
from bench.library import memory

SLOTS = 512
IDLE_WORKERS = 8
ACTIVE_WORKERS = max(COUNTS) + 2
TIMEOUT = 30
ROUNDS = 3
COLUMNS = ("trial", "state", "shape", "connections", "workers", "entered", "completed",
           "reused", "base_kib", "rss_kib", "peak_kib", "cpu_ms")


def plan():
    cases = [("idle", "-", n) for n in (*COUNTS, SLOTS)]
    cases.extend((state, shape, n) for state in ("head", "trailers", "full")
                 for shape in SHAPES for n in COUNTS)
    for trial in range(1, ROUNDS + 1):
        for state, shape, n in cases if trial % 2 else reversed(cases):
            yield trial, state, shape, n


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def reply(peer):
    response = HTTPResponse(peer)
    response.begin()
    require(response.status == 200 and not response.will_close, response.status)
    return response


def check(peer, path, expected):
    peer.sendall(b"GET " + path + b" HTTP/1.1\r\nHost: a\r\n\r\n")
    with reply(peer) as response:
        require(response.read() == expected, path)


def connect(address):
    return socket.create_connection(address, TIMEOUT)


def start(child, address):
    deadline = time.monotonic() + TIMEOUT
    while child.poll() is None and time.monotonic() < deadline:
        try:
            with connect(address) as peer:
                check(peer, b"/entered", b"0")
            return
        except ConnectionRefusedError:
            time.sleep(.01)
    raise RuntimeError(f"listener did not start, exit {child.poll()}")


def hold(peers, address, state, shape, stack):
    if state == "idle":
        for peer in peers:
            check(peer, b"/entered", b"0")
        return 0, []
    pending = []
    for peer in peers:
        peer.sendall(request(state, shape))
        if state == "full":
            response = stack.enter_context(reply(peer))
            require(response.headers.get_all("X-Pad") == ["r" * 700] * 90, "response fields")
            require(response.read(1) == b"a", "first byte")
            pending.append(response)
    deadline = time.monotonic() + TIMEOUT
    entered = 0
    with connect(address) as control:
        while time.monotonic() < deadline:
            control.sendall(b"GET /entered HTTP/1.1\r\nHost: a\r\n\r\n")
            with reply(control) as response:
                entered = int(response.read())
            if entered == len(peers):
                return entered, pending
            time.sleep(.02)
    raise RuntimeError(f"only {entered} of {len(peers)} entered")


def finish(peers, address, state, pending):
    completed = reused = 0
    if state != "idle":
        with connect(address) as control:
            check(control, b"/release", b"ok")
        for i, peer in enumerate(peers):
            with pending[i] if state == "full" else reply(peer) as response:
                expected = b"b" if state == "full" else b"released"
                require(response.read() == expected, "incomplete held response")
                completed += 1
    for peer in peers:
        check(peer, b"/entered", b"0")
        reused += 1
    return completed, reused


def cpu():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def rss(pid):
    # smaps_rollup walks page tables. VmHWM is a separate kernel estimate.
    return memory(pid, "smaps_rollup", "Rss")


def measure(binary, trial, state, shape, count):
    with socket.create_server(("127.0.0.1", 0)) as probe:
        address = probe.getsockname()
    workers = IDLE_WORKERS if state == "idle" else ACTIVE_WORKERS
    before = cpu()
    child = subprocess.Popen([binary, str(address[1]), str(SLOTS), str(workers), "1"])
    try:
        start(child, address)
        if state in ("head", "trailers"):
            with connect(address) as peer:
                peer.sendall(request(state, shape, 1))
                status = peer.recv(12, socket.MSG_WAITALL)
                require(status in (b"HTTP/1.1 431", b"HTTP/1.1 400"), status)
        time.sleep(.1)
        base = rss(child.pid)
        with ExitStack() as stack:
            peers = [stack.enter_context(connect(address)) for _ in range(count)]
            entered, pending = hold(peers, address, state, shape, stack)
            time.sleep(1)
            sample = rss(child.pid)
            peak = memory(child.pid, "status", "VmHWM")
            completed, reused = finish(peers, address, state, pending)
    finally:
        child.kill()
        child.wait()
    return dict(trial=trial, state=state, shape=shape, connections=count, workers=workers,
                entered=entered, completed=completed, reused=reused, base_kib=base, rss_kib=sample,
                peak_kib=peak, cpu_ms=round((cpu() - before) * 1000, 2))


def report(rows):
    require(len(rows) == len(list(plan())), "missing or extra trials")
    groups = {}
    for row, key in zip(rows, plan(), strict=True):
        trial, state, shape, n = key
        require((int(row["trial"]), row["state"], row["shape"], int(row["connections"])) == key,
                "wrong case order")
        active = state != "idle"
        require(int(row["workers"]) == (ACTIVE_WORKERS if active else IDLE_WORKERS), "worker count")
        require(int(row["reused"]) == n, "incomplete reuse")
        require(int(row["entered"]) == int(row["completed"]) == (n if active else 0), "incomplete hold")
        groups.setdefault((state, shape, n), []).append(int(row["rss_kib"]))
    for (state, shape, n), values in groups.items():
        if n == COUNTS[0]:
            continue
        low = groups[state, shape, COUNTS[0]]
        slope = (statistics.median(values) - statistics.median(low)) / (n - COUNTS[0])
        print(state, shape, n, f"{slope:.2f} KiB/peer", f"{min(low)}..{max(low)} -> {min(values)}..{max(values)} KiB")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--binary", type=Path, help="run the matrix instead of reading it")
    args = parser.parse_args()
    if args.binary:
        with args.csv.open("x", newline="") as output:
            writer = csv.DictWriter(output, COLUMNS, lineterminator="\n")
            writer.writeheader()
            for case in plan():
                writer.writerow(measure(args.binary.resolve(), *case))
                output.flush()
    with args.csv.open(newline="") as stream:
        report(list(csv.DictReader(stream)))
