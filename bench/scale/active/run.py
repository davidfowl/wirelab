"""A wave of checked GETs on the original connections, without retries."""
import argparse
import json
from pathlib import Path
import random
import select
import socket
import subprocess
import tempfile
import time
from unittest.mock import patch

from bench.library import memory, process_clock
from bench.scale.run import COPY, NGINX, command, listener, store
from comparison.boundary.run import PORTS, programs
from tests.interop import server

CONTROL = "nginx x4 repeat"
ENGINES = (*(name for name in NGINX if name != COPY), CONTROL, "Go", "Node", "Kestrel", "C#", "Blood", "Rattle")
WITH_HYPER = (*ENGINES, "Hyper")
SIZES = (100, 1000)
WAVES = 20
SAMPLE_SECONDS = .025


def plan(rounds, engines=ENGINES, sizes=SIZES):
    for trial in range(1, rounds + 1):
        for size in sizes:
            names = list(engines)
            random.Random(f"active {trial} {size}").shuffle(names)
            for name in names:
                yield trial, size, name


def quantiles(values):
    values = sorted(values)
    # Nearest rank, in microseconds. Keep the slowest client visible.
    return [round(values[(p * len(values) - 1) // 100] / 1000, 2) for p in (50, 99, 100)]


def summarize(trace, size, waves):
    wall = trace["wall_ns"]
    if len(trace["waves"]) != waves or len(trace["released_ns"]) != waves or wall <= 0:
        raise ValueError("incomplete trial")
    dispatch, write, exchange, total, peaks, spans = [], [], [], [], [], []
    previous = 0
    for release, group in zip(trace["released_ns"], trace["waves"]):
        if release < previous or len(group) != size:
            raise ValueError("overlapping or incomplete wave")
        events = []
        for start, sent, end in group:
            if not release <= start <= sent <= end <= wall:
                raise ValueError("invalid client clocks")
            dispatch.append(start - release)
            write.append(sent - start)
            exchange.append(end - start)
            total.append(end - release)
            if end > sent:
                events.extend(((sent, 1), (end, -1)))
        # Half-open intervals. A reply at t leaves before a write at t joins.
        peak = live = 0
        for _, delta in sorted(events):
            live += delta
            peak = max(peak, live)
        peaks.append(peak)
        previous = max(end for _, _, end in group)
        spans.append(previous - release)
    return dict(wall_ns=wall, checked=len(total), peak_waiters=peaks, wave_ns=spans,
                dispatch_us=quantiles(dispatch), write_us=quantiles(write),
                exchange_us=quantiles(exchange), release_us=quantiles(total))


def processes(pid):
    # Some kernels omit /proc/PID/task/PID/children. Read PPid outside
    # the timed interval and include all four nginx workers in both sums.
    children = []
    for path in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = path.read_text().rsplit(")", 1)[1].split()
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
        if int(fields[1]) == pid:
            children.append(int(path.parent.name))
    return [pid, *children]


def resident(pids):
    return sum(memory(pid, "smaps_rollup", "Pss") for pid in pids)


def measure(proc, load, port, size, engine, *, include_driver=False, driver_prefix=(), observe=None):
    store(port, bytes(range(3)))
    pids = processes(proc.pid)
    workers = NGINX.get(engine, 1)
    if len(pids) != (1 if workers == 1 else workers + 1):
        raise RuntimeError("unexpected process count")
    clocks = [process_clock(pid) for pid in pids]
    idle = resident(pids)
    # Keep stderr local. Even an interrupted run should identify the failed phase.
    with subprocess.Popen([*driver_prefix, load, str(port), str(size), str(WAVES)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as client:
        try:
            if client.stdout.readline() != "ready\n":
                return dict(status="warmup failed")
            warm = resident(pids)
            samples = []
            if observe:
                placement_start = observe(proc.pid, client.pid)
            if include_driver:
                client_clock = process_clock(client.pid)
                client_start = client_clock()
            start = time.monotonic()
            before = sum(clock() for clock in clocks)
            client.stdin.write("go\n")
            client.stdin.flush()
            while not select.select([client.stdout], [], [], SAMPLE_SECONDS)[0]:
                if time.monotonic() - start > 90:
                    return dict(status="trial timeout")
                samples.append(resident(pids))
            if client.stdout.readline() != "done\n":
                return dict(status="wave failed")
            spent = sum(clock() for clock in clocks) - before
            if include_driver:
                # Read before draining the trace or authorizing the driver to exit.
                client_cpu = client_clock() - client_start
            if observe:
                placement_end = observe(proc.pid, client.pid)
            end = resident(pids)
            trace = json.loads(client.stdout.readline())
            client.stdin.close()
            if client.wait(timeout=10) or proc.poll() is not None or sorted(processes(proc.pid)) != sorted(pids):
                return dict(status="process changed")
        finally:
            if client.poll() is None:
                client.kill()
                client.wait()
    result = dict(status="ok", cpu_ns=spent, idle_kib=idle, warm_kib=warm,
                  samples_kib=samples, end_kib=end, **summarize(trace, size, WAVES))
    if observe:
        result.update(placement_start=placement_start, placement_end=placement_end)
    if include_driver:
        result.update(client_cpu_ns=client_cpu, released_ns=trace["released_ns"])
    return result


def parse_servers(parser):
    parser.add_argument("--hyper", type=Path, help="include a release build of hyper-store")
    parser.add_argument("--server", choices=WITH_HYPER, action="append")
    args = parser.parse_args()
    if not args.server:
        args.server = WITH_HYPER if args.hyper else ENGINES
    if "Hyper" in args.server and not (args.hyper and args.hyper.is_file()):
        parser.error("Hyper requires --hyper pointing to hyper-store")
    return args


def store_command(engine, work, port, size, go, nginx, hyper):
    if engine == "Hyper":
        return [str(hyper.resolve()), str(port)]
    host = "nginx" if engine in NGINX else engine
    with patch.dict(PORTS, {host: port}):
        return command(engine, programs(work, go, nginx)[host], work, size)


def trial(name, size, load, go, nginx, hyper=None):
    engine = "nginx x4" if name == CONTROL else name
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        # Avoid collisions with fixed-port suites in a shared namespace.
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        cmd = store_command(engine, work, port, size, go, nginx, hyper)
        with server(cmd, port) as proc:
            return dict(measure(proc, load, port, size, engine), **listener(engine, size))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--go-origin", required=True, type=Path)
    parser.add_argument("--nginx", required=True, type=Path)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--size", type=int, choices=SIZES, action="append")
    args = parse_servers(parser)
    if not __debug__:
        parser.error("store checks require assertions")
    with tempfile.TemporaryDirectory() as folder:
        load = Path(folder) / "active"
        subprocess.run(["go", "build", "-o", load, Path(__file__).with_name("main.go")], check=True)
        for number, size, engine in plan(args.rounds, args.server, args.size or SIZES):
            row = dict(round=number, clients=size, server=engine)
            print(json.dumps(dict(**row, **trial(engine, size, load, args.go_origin, args.nginx, args.hyper)),
                             separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
