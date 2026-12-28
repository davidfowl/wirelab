"""Completion counts from the same build with one line per returned epoll wait."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile

from bench.scale.active import run
from bench.scale.rattle_active_skew import load, rooms
from bench.scale.rattle_claim_expiry import pins
from bench.scale.rattle_watches.trial import require
from .trial import PROBE, plan, setup

# Two blocks, both orders. No timing from these instrumented launches.
CASES = (("single", False), ("spread", True), ("spread", False), ("single", True))
PATHS = ("wait", "home", "neighbor", "probe")
RESULTS = ("guest", "empty", "listen", "stale", "bell", "error")


def measure(binary, driver, shape, direct):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = dict(os.environ, WIRELAB_PROBE_TRACE="1")
    if not direct:
        env["WIRELAB_NO_PROBE"] = "1"
    cmd = [str(binary), str(port), "8", "1024", "4"]
    with tempfile.TemporaryFile() as trace, run.server(cmd, port, env=env, stderr=trace) as proc:
        edge = []

        def observe(pid, port, clients):
            if edge:
                edge.append(os.fstat(trace.fileno()).st_size)
            owners = rooms.observe(pid, port, clients, width=4)
            if not edge:
                edge.append(os.fstat(trace.fileno()).st_size)
            return owners

        data = load.measure(proc, driver, port, 4, shape, observe)
        start, end = edge
        captured = os.pread(trace.fileno(), end-start, start)
        require(len(captured) == end-start and captured.endswith(b"\n"), "incomplete trace")
        if start:
            require(os.pread(trace.fileno(), 1, start-1) == b"\n", "split trace")
    result = data.pop("result")
    return dict(**data, checked=result["checked"], events=captured.decode().splitlines())


def capture(path, folder, driver):
    setup(driver)
    binary = folder/"probe"
    pins.verify({"probe": binary})
    with path.open("x") as stream:
        for shape, direct in CASES + CASES[::-1]:
            row = dict(server=PROBE, driver=load.DRIVER, shape=shape, direct=direct)
            try:
                row.update(measure(binary, driver, shape, direct))
            except (AssertionError, ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=stream, flush=True)
    pins.verify({"probe": binary})
    setup(driver)


def count(events, direct):
    totals = Counter()
    last, incoming, outgoing = {}, {}, {}
    for event in events:
        mark, home, worker, target, path, result = event.split()
        home, worker, target = map(int, (home, worker, target))
        require(mark == "poll" and path in PATHS and result in RESULTS, "mark")
        require(home > 0 and target > 0 and worker in (0, 1), "identity")
        require((home != target) == (path == "neighbor"), "target")
        if path == "neighbor":
            require(incoming.setdefault(target, home) == home, "two sources")
            require(outgoing.setdefault(home, target) == target, "two targets")
        require(worker == 1 or path == "wait", "dedicated worker")
        if direct and path in ("home", "neighbor"):
            # An ordinary wait can discard an earlier opportunity. A
            # two-set wait cannot skip it while the helper is enabled.
            require(last.get((home, worker), ("", ""))[1] != "guest", "missed probe")
        if path == "probe":
            require(direct, "disabled probe")
            # The first opportunity may have been earned during warmup.
            prior, outcome = last.get((home, worker), ("boundary", "guest"))
            require(outcome == "guest", "unearned probe")
            totals["after_"+prior, result] += 1
        last[home, worker] = path, result
        totals[path, result] += 1
    require(len({home for home, _ in last} | set(incoming)) <= 4, "room limit")
    require(totals.total() and not sum(totals[p, "error"] for p in PATHS), "wait error")
    return totals


def read(lines):
    groups = {}
    for line, case in zip(lines, CASES + CASES[::-1], strict=True):
        row = json.loads(line)
        require("failure" not in row, row.get("failure", "trial"))
        require((row["server"], row["driver"], row["shape"], row["direct"]) == (PROBE, load.DRIVER, *case),
                "order or binary")
        require(row["checked"] == load.HOT * load.WAVES and row["reused"] == load.OPEN, "replies")
        require(row["end_map"] == sha256(row["owners"].encode()).hexdigest(), "changed owners")
        require(row["selected"] == load.select_indices(row["owners"], 4, row["shape"]), "assignment")
        totals = count(row["events"], row["direct"])
        if row["direct"]:
            require(totals["probe", "guest"] + totals["probe", "empty"] > 0, "unused probe")
        groups.setdefault(case, Counter()).update(totals)
    return groups


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", nargs=2, type=Path)
    args = parser.parse_args()
    with plan():
        if args.capture:
            capture(args.path, *(p.resolve() for p in args.capture))
        with args.path.open() as stream:
            groups = read(stream)
    print("shape direct path", *RESULTS)
    for case, group in groups.items():
        for path in (*PATHS, "after_boundary", "after_wait", "after_home", "after_neighbor", "after_probe"):
            print(*case, path, *(group[path, result] for result in RESULTS))
