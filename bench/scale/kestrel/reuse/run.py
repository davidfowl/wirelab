"""Run bounded comparisons. The gray-code cycle changes just one string per step."""
import argparse
from functools import partial
import json
import multiprocessing as mp
import os
from pathlib import Path
import socket
import subprocess
import time

from bench.library import PER_CONNECTION, exchange
from bench.paired.run import allocated
from comparison.boundary.run import PORTS, TIMEOUT
from conformance.run import child
from tests.interop import port_lock
from ..dated import run as driver

PATTERNS = {"repeat": (0,), "change": (0, 1, 3, 2)}


def messages(size, pattern):
    packets = []
    for i in range(PER_CONNECTION):
        number = pattern[i % len(pattern)]
        path = (b"/control/links", b"/control/Links")[number // 2]
        domain = (b"example.org", b"example.net")[number % 2]
        final = i + 1 == PER_CONNECTION
        suffix = b"Connection: close\r\n" if final else b""
        wire = b"GET " + path + b" HTTP/1.1\r\nHost: " + domain + b"\r\n" + suffix + b"\r\n"
        packets.append((wire, (bytes(range(256)) * 257)[number:number + size], final))
    return packets


def drive(engine, count, packets):
    times = []
    for _ in range(count):
        start = time.perf_counter_ns()
        with socket.create_connection(("127.0.0.1", PORTS[engine]), TIMEOUT) as peer, peer.makefile("rb") as reader:
            for wire, expected, final in packets:
                before = int(time.time())
                peer.sendall(wire)
                exchange(reader, engine, before, final, expected)
                end = time.perf_counter_ns()
                times.append(end - start)
                start = end
    return times


def lane(engine, size, count, *, pattern):
    packets = messages(size, PATTERNS[pattern])
    driver.ready.wait(timeout=TIMEOUT)
    start = time.monotonic_ns()
    cpu = time.process_time_ns()
    times = drive(engine, count, packets)
    return start, time.monotonic_ns(), time.process_time_ns() - cpu, times


def controls(folder):
    port = PORTS["C#"]
    for name in ("stock", "shared", "host", "target"):
        args = ["dotnet", str(folder / name / "Paired.dll"), "C#", str(port), "3"]
        with port_lock(port), child(args, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    bufsize=0) as proc, proc.stdin:
            allocated(proc)
            for label, pattern in (("repeat", (0,)), ("host", (0, 1)), ("target", (0, 2))):
                packets = messages(3, pattern)
                if name == label:
                    # The server keeps sending the first body. Check the actual
                    # bytes through the other 63 exchanges, including the close.
                    stale = packets[0][1]
                    if sum(payload != stale for _, payload, _ in packets) != 32:
                        raise ValueError("control did not change")
                    drive("C#", 1, [(wire, stale, final) for wire, _, final in packets])
                    print(name, label, "32 stale bodies")
                else:
                    drive("C#", 1, packets)
                    print(name, label, "pass")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("mode", choices=("controls", "smoke", "full"))
    args = parser.parse_args()
    if not __debug__ or os.environ.get("DOTNET_PROCESSOR_COUNT") != "2":
        parser.error("enable assertions and set DOTNET_PROCESSOR_COUNT=2")
    folder = args.folder.resolve()
    settings = json.loads((folder / "stock/Paired.runtimeconfig.json").read_text())["runtimeOptions"]["configProperties"]
    if settings["System.GC.Server"] is not True or settings["System.Runtime.TieredCompilation"] is not False:
        raise ValueError("unexpected runtime settings")
    if args.mode == "controls":
        return controls(folder)
    context = mp.get_context("spawn")
    with context.Pool(driver.LANES, driver.initialize, (context.Barrier(driver.LANES),)) as pool:
        for index, size, name in driver.schedule():
            if args.mode == "smoke" and (index > 1 or name.endswith("2")):
                continue
            order = ("repeat", "change") if index % 2 else ("change", "repeat")
            for pattern in order:
                result = driver.trial(pool, folder, index, size, name, worker=partial(lane, pattern=pattern))
                print(json.dumps(dict(pattern=pattern, **result), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
