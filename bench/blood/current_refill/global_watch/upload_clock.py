"""Locate a long connect, if any, within the existing slow-body test."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path
from time import monotonic_ns, process_time_ns, sleep
from unittest.mock import patch

from bench.library import memory, process_clock
from tests.library import slow_bodies as slow
from ..queue_full import hosted, require
from .vacancy_gate import HEAD


def plan(reverse):
    rows = [(n, delay) for n in (1, 2, 4) for delay in (0, 300)]
    return rows[::-1] if reverse else rows


def trial(binary, row, observer=None):
    calls, reads = [], []
    row.update(connect=calls, get=reads)
    with hosted(binary, row["watches"], 512, observe_listener=observer) as (proc, port):
        clock = process_clock(proc.pid)
        connect, get = slow.connect, slow.get

        def opening(address):
            if observer is not None:
                observer.before()
            before = monotonic_ns()
            peer = connect(address)
            calls.append([before, monotonic_ns()])
            if observer is not None:
                observer.after(peer)
            return peer

        def reading(peer, timeout):
            before = monotonic_ns()
            get(peer, timeout)
            reads.append([before, monotonic_ns()])

        with patch.object(slow, "connect", opening), patch.object(slow, "get", reading):
            if row["delay_ms"]:
                sleep(row["delay_ms"] / 1000)
            client, server = process_time_ns(), clock()
            row["message"] = slow.half(port)
            row.update(client_ns=process_time_ns()-client, server_ns=clock()-server,
                       peak_kib=memory(proc.pid, "status", "VmHWM"))
        require(proc.poll() is None, "process")


def capture(path, binary, reverse):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1} and slow.WORKERS == 8, "workload")
    with path.open("x") as out:
        for n, delay in plan(reverse):
            require(sha256(binary.read_bytes()).hexdigest() == HEAD, "build")
            row = dict(sha256=HEAD, watches=n, delay_ms=delay)
            try:
                trial(binary, row)
            except (ValueError, OSError, AssertionError, RuntimeError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=out, flush=True)
    require(sha256(binary.read_bytes()).hexdigest() == HEAD, "build changed")


def review(r, n, delay, pin=HEAD):
    require((r["sha256"], r["watches"], r["delay_ms"]) == (pin, n, delay), "arm")
    require("failure" not in r and r["message"].startswith("160 unfinished bodies,"), "protocol")
    calls, reads = r["connect"], r["get"]
    require(len(calls) == 161 and len(reads) == 2, "sample count")
    stamps = [t for item in calls + reads for t in item]
    require(stamps == sorted(stamps) and all(type(t) is int and t > 0 for t in stamps), "timeline")
    require(reads[1][0]-reads[0][1] >= 300_000_000, "second GET")
    require(min(r["server_ns"], r["client_ns"], r["peak_kib"]) > 0, "resources")
    longest, number = max((b-a, i) for i, (a, b) in enumerate(calls, 1))
    return (number, longest, reads[0][1]-calls[0][0], reads[0][1]-calls[-1][0],
            reads[0][1]-reads[0][0], reads[1][1]-reads[1][0])


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("path", type=Path)
    p.add_argument("--reverse", action="store_true")
    p.add_argument("--capture", type=Path)
    args = p.parse_args()
    if args.capture:
        capture(args.path, args.capture.resolve(), args.reverse)
    for line, (n, delay) in zip(args.path.read_text().splitlines(), plan(args.reverse), strict=True):
        number, *times = review(json.loads(line), n, delay)
        print(n, delay, number, *(round(t/1e6, 3) for t in times))
