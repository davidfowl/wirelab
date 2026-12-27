"""Six finite rotations of the pinned paired host, checking every GET."""
import argparse
import json
from math import ceil
import multiprocessing as mp
import os
from pathlib import Path
import subprocess
import time

from bench.library import drive, PER_CONNECTION, memory, process_clock
from bench.paired.run import allocated
from comparison.boundary.run import PORTS, TIMEOUT
from conformance.run import child
from tests.interop import port_lock
from tests.library.consumers import request
from .build import digest, FILES

LANES = 4
WARM = 16
MEASURE = 64
NAMES = ("stock", "shared", "kestrel", "stock2", "shared2", "kestrel2")
CORE = "Microsoft.AspNetCore.Server.Kestrel.Core.dll"
CORE_HASH = "7f313f0e9bae9dbc0fa35545a84429bf6ac8e43c2e3c4ca10c80476b5715a7ea"


def schedule():
    for i in range(6):
        for size in ((3, 65536) if i % 2 == 0 else (65536, 3)):
            for name in NAMES[i:] + NAMES[:i]:
                yield i + 1, size, name


def initialize(barrier):
    global ready
    ready = barrier


def lane(engine, size, count):
    target = b"/control/links" if size == 3 else b"/stored-body"
    regular = request(b"GET", target)
    closing = request(b"GET", target, b"Connection: close\r\n")
    body = None if size == 3 else bytes(range(256)) * 256
    ready.wait(timeout=TIMEOUT)
    began = time.monotonic_ns()
    cpu = time.process_time_ns()
    times = drive(engine, count, regular, closing, body)
    return began, time.monotonic_ns(), time.process_time_ns() - cpu, times


def runtime(pid):
    paths = [Path(line.split()[-1]) for line in Path(f"/proc/{pid}/maps").read_text().splitlines()
             if line.endswith("/" + CORE)]
    files = set(paths)
    if len(files) != 1 or paths[0].parent.name != "11.0.1":
        raise ValueError("expected ASP.NET Core 11.0.1")
    if digest(paths[0]) != CORE_HASH:
        raise ValueError("Kestrel Core binary changed")
    return CORE_HASH


def hashes(folder):
    return {name: digest(folder / name) for name in FILES}


def summary(values):
    values = sorted(values)
    return [len(values), values[ceil(.5 * len(values)) - 1], values[ceil(.99 * len(values)) - 1], values[-1]]


def trial(pool, folder, index, size, name, *, worker=lane, extra_args=()):
    engine = "Kestrel" if name.startswith("kestrel") else "C#"
    host = folder / ("shared" if name.startswith("shared") else "stock")
    port = PORTS[engine]
    pins = hashes(host)
    args = ["dotnet", str(host / "Paired.dll"), engine, str(port), str(size), *extra_args]

    def batch(count):
        return pool.starmap(worker, [(engine, size, count // LANES)] * LANES, chunksize=1)

    with port_lock(port), child(args, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                bufsize=0) as proc, proc.stdin:
        allocated(proc)
        batch(WARM)
        core = runtime(proc.pid) if engine == "Kestrel" else None
        before = memory(proc.pid, "smaps_rollup", "Pss")
        clock = process_clock(proc.pid)
        initial = allocated(proc)
        cpu = clock()
        t0 = time.monotonic_ns()
        groups = batch(MEASURE)
        wall = time.monotonic_ns() - t0
        cpu = clock() - cpu
        total = allocated(proc) - initial
        final = memory(proc.pid, "smaps_rollup", "Pss")
        peak = max(memory(proc.pid, "status", "VmHWM"), memory(proc.pid, "smaps_rollup", "Rss"))
        if proc.poll() is not None or pins != hashes(host):
            raise ValueError("process or files changed")
    samples = [v for _, _, _, lane_times in groups for v in lane_times]
    return dict(index=index, size=size, name=name, engine=engine, pins=pins, core=core,
                warm=WARM * PER_CONNECTION, connections=MEASURE, cpu_ns=cpu, wall_ns=wall,
                allocated=total, pss_kib=[before, final], peak_kib=peak,
                clients=[[a-t0, b-t0, c, len(times)] for a, b, c, times in groups],
                all=summary(samples), fresh=summary(samples[::PER_CONNECTION]),
                reused=summary([v for i, v in enumerate(samples) if i % PER_CONNECTION]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    if not __debug__ or os.environ.get("DOTNET_PROCESSOR_COUNT") != "2":
        parser.error("enable assertions and export DOTNET_PROCESSOR_COUNT=2")
    host = args.folder / "stock/Paired.runtimeconfig.json"
    settings = json.loads(host.read_text())["runtimeOptions"]["configProperties"]
    if settings["System.GC.Server"] is not True or settings["System.Runtime.TieredCompilation"] is not False:
        raise ValueError("unexpected runtime settings")
    context = mp.get_context("spawn")
    with context.Pool(LANES, initialize, (context.Barrier(LANES),)) as pool:
        for index, size, name in schedule():
            if args.smoke and (index > 1 or name.endswith("2")):
                continue
            print(json.dumps(trial(pool, args.folder.resolve(), index, size, name),
                             separators=(",", ":")), flush=True)
