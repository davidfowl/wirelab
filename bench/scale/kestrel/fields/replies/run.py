"""Keep the borrowed endpoint and four-lane measurement boundaries unchanged."""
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

from ..run import BODIES, NAMES, VALUES, packet, drive, driver, PORTS, port_lock, child, allocated

SIZES = {"short": 3, "wide": 3, "large": 65536}
MODES = ("borrow", "cache")
# Missing, two distinct singles, both orders, and an unrecognized value.
CASES = ((), (0,), (1,), (0, 1), (1, 0), (2,))


def schedule():
    rng = random.Random(294)
    for index in range(1, 6):
        for kind in (list(SIZES) if index % 2 else list(SIZES)[::-1]):
            for suffix in ("", "2"):
                names = list(MODES)
                rng.shuffle(names)
                for name in names:
                    yield index, kind, name + suffix


def body(size, code):
    if size == 3:
        return BODIES[code]
    return BODIES[code] + (bytes(range(256)) * 256)[3:]


def packets(kind, alias=False):
    replies = [body(SIZES[kind], i) for i in range(6)]
    batch = []
    for i in range(driver.PER_CONNECTION):
        last = i == driver.PER_CONNECTION - 1
        code = 0 if kind == "short" else i % len(CASES)
        fields = [(NAMES[2*j], VALUES[value]) for j, value in enumerate(CASES[code])]
        if kind != "short":
            # Host and the final Connection count toward 50.
            pad = [(f"X-Pad-{n:02d}".encode(), b"value") for n in range(49 - last - len(fields))]
            fields = pad[:24] + fields + pad[24:]
        batch.append(packet(fields, replies[3 if alias and code == 4 else code], last))
    return batch


def lane(engine, size, count, *, kind):
    if SIZES[kind] != size:
        raise ValueError("wrong reply size")
    batch = packets(kind)
    driver.ready.wait(timeout=driver.TIMEOUT)
    start = time.monotonic_ns()
    cpu = time.process_time_ns()
    times = drive(engine, count, batch)
    return start, time.monotonic_ns(), time.process_time_ns() - cpu, times


def controls(folder):
    port = PORTS["C#"]
    for size, mode in product((3, 65536), (*MODES, "alias")):
        args = ["dotnet", str(folder / "stock/Paired.dll"), "C#", str(port), str(size), mode]
        with port_lock(port), child(args, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    bufsize=0) as proc, proc.stdin:
            allocated(proc)
            for kind, value in SIZES.items():
                if value == size:
                    drive("C#", 1, packets(kind, mode == "alias"))
            codes = []
            for width in (3, 2):
                probes = []
                for values in product(VALUES, repeat=width):
                    fields = [(k, b"\t" + v + b" ") for k, v in zip(NAMES[:width], values, strict=True)]
                    selected = values[::2]
                    code = {(b"value",): 1, (b"two",): 2, (b"value", b"two"): 3,
                            (b"two", b"value"): 4}.get(selected, 5)
                    if mode == "alias" and code == 4:
                        code = 3
                    probes.append(packet(fields, body(size, code), len(probes) + 1 == 4**width))
                    codes.append(str(code))
                drive("C#", 1, probes)
            print(size, mode, "".join(codes), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("action", choices=("controls", "full"))
    parser.add_argument("--round", type=int, choices=range(1, 6))
    args = parser.parse_args()
    if not __debug__ or os.environ.get("DOTNET_PROCESSOR_COUNT") != "2":
        parser.error("enable assertions and set DOTNET_PROCESSOR_COUNT=2")
    folder = args.folder.resolve()
    config = json.loads((folder / "stock/Paired.runtimeconfig.json").read_text())
    settings = config["runtimeOptions"]["configProperties"]
    if settings["System.GC.Server"] is not True or settings["System.Runtime.TieredCompilation"] is not False:
        raise ValueError("unexpected runtime")
    if args.action == "controls":
        controls(folder)
    else:
        context = mp.get_context("spawn")
        with context.Pool(driver.LANES, driver.initialize, (context.Barrier(driver.LANES),)) as pool:
            for index, kind, name in schedule():
                if args.round is None or index == args.round:
                    row = driver.trial(pool, folder, index, SIZES[kind], name,
                                       worker=partial(lane, kind=kind), extra_args=(name.removesuffix("2"),))
                    print(json.dumps(dict(kind=kind, **row), separators=(",", ":")), flush=True)
