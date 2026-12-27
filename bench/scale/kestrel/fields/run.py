"""Fresh .NET processes measuring the same two ordinary GETs on each API."""
import argparse
from functools import partial
from itertools import product
import json
import multiprocessing as mp
import os
from pathlib import Path
import random
import subprocess
import time

from bench.library import PER_CONNECTION
from bench.paired.run import allocated
from comparison.boundary.run import PORTS
from conformance.run import child
from tests.interop import port_lock
from ..dated import run as driver
from ..reuse.run import drive

MODES = ("full", "project", "route", "borrow", "kestrel")
BODIES = (b"nil", b"one", b"two", b"1,2", b"2,1", b"???")
VALUES = (b"value", b"two", b"Value", b"")
NAMES = (b"X-FieLd-24", b"x-FIELD-25", b"x-field-24")
SHORT = "short"
WIDE = "wide"


def schedule():
    rng = random.Random(294)
    for index in range(1, 6):
        for kind in ((SHORT, WIDE) if index % 2 else (WIDE, SHORT)):
            for suffix in ("", "2"):
                order = list(MODES)
                rng.shuffle(order)
                for mode in order:
                    yield index, kind, mode + suffix


def packet(fields, body, close):
    lines = [b"GET /stored-body HTTP/1.1", b"Host: example.org"]
    if close:
        lines.append(b"Connection: close")
    lines.extend(k + b": " + v for k, v in fields)
    return b"\r\n".join(lines) + b"\r\n\r\n", body, close


def packets(kind):
    fields = [(f"X-Field-{i:02d}".encode(), b"value") for i in range(49)] if kind == WIDE else []
    body = BODIES[int(kind == WIDE)]
    return [packet(fields, body, False)] * (PER_CONNECTION - 1) + [packet(fields[:48], body, True)]


def lane(engine, size, count, *, kind):
    if size != 3:
        raise ValueError("reply size")
    batch = packets(kind)
    driver.ready.wait(timeout=driver.TIMEOUT)
    start = time.monotonic_ns()
    cpu = time.process_time_ns()
    times = drive(engine, count, batch)
    return start, time.monotonic_ns(), time.process_time_ns() - cpu, times


def controls(folder):
    for mode in (*MODES, "first", "neighbor"):
        engine = "Kestrel" if mode == "kestrel" else "C#"
        port = PORTS[engine]
        args = ["dotnet", str(folder / "stock/Paired.dll"), engine, str(port), "3", mode]
        with port_lock(port), child(args, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    bufsize=0) as proc, proc.stdin:
            allocated(proc)
            if mode == "kestrel":
                driver.runtime(proc.pid)
            for kind in (SHORT, WIDE):
                drive(engine, 1, packets(kind))
            probes, codes = [], []
            for values in product(VALUES, repeat=3):
                # Use a lookup over complete sequences, independent of the C# accumulator.
                selected = (values[0], values[2])
                if mode == "first":
                    selected = selected[:1]
                if mode == "neighbor":
                    selected = (values[1],)
                code = {(b"value",): 1, (b"two",): 2, (b"value", b"two"): 3,
                        (b"two", b"value"): 4}.get(selected, 5)
                fields = [(k, b"\t" + v + b"  ") for k, v in zip(NAMES, values, strict=True)]
                probes.append(packet(fields, BODIES[code], len(probes) == 63))
                codes.append(code)
            drive(engine, 1, probes)
            singles = []
            for a, b in product(range(4), repeat=2):
                values = [(NAMES[0], VALUES[a]), (NAMES[1], VALUES[b])]
                code = (1, 2, 5, 5)[b if mode == "neighbor" else a]
                singles.append(packet(values, BODIES[code], a == b == 3))
                codes.append(code)
            drive(engine, 1, singles)
            print(mode, "".join(map(str, codes)), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("action", choices=("controls", "smoke", "full"))
    parser.add_argument("--round", type=int, choices=range(1, 6))
    args = parser.parse_args()
    if args.round is not None and args.action != "full":
        parser.error("--round only applies to full")
    if not __debug__ or os.environ.get("DOTNET_PROCESSOR_COUNT") != "2":
        parser.error("enable assertions and set DOTNET_PROCESSOR_COUNT=2")
    folder = args.folder.resolve()
    settings = json.loads((folder / "stock/Paired.runtimeconfig.json").read_text())["runtimeOptions"]["configProperties"]
    if settings["System.GC.Server"] is not True or settings["System.Runtime.TieredCompilation"] is not False:
        raise ValueError("unexpected runtime settings")
    if args.action == "controls":
        return controls(folder)
    context = mp.get_context("spawn")
    with context.Pool(driver.LANES, driver.initialize, (context.Barrier(driver.LANES),)) as pool:
        for index, kind, name in schedule():
            if args.round is not None and index != args.round:
                continue
            if args.action == "smoke" and (index > 1 or name.endswith("2")):
                continue
            result = driver.trial(pool, folder, index, 3, name, worker=partial(lane, kind=kind),
                                  extra_args=(name.removesuffix("2"),))
            print(json.dumps(dict(kind=kind, **result), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
